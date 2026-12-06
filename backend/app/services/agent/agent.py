import json
import time
import uuid
import asyncio
import logging
from typing import Dict, Any, Optional, List
from sqlalchemy.orm import Session
from google.genai import types

from app.database import SessionLocal
from app.models.entities import (
    Ticket, Customer, OrderRecord, Message, AgentTrace,
    AdminNotification, AgentPolicyConfig, utc_now
)
from app.services.llm.factory import get_llm_provider
from app.services.state_service import serialize_ticket, serialize_message, serialize_notification
from app.services.realtime import manager, safe_broadcast
from app.services.copilot import generate_suggestion, generate_suggestion_async
from app.services.agent.locks import get_ticket_lock
from app.services.agent.declarations import GEMINI_TOOLS
from app.services.agent.tools import ToolContext, execute_d2c_tool
from app.services.agent.prompts import build_system_instruction, build_user_context_prompt
from app.services.agent.policy_rules import (
    validate_reply_citations,
    evaluate_confidence_routing,
    apply_confidence_note,
)
from app.services.agent.action_authorizer import detect_prompt_injection, _escalate_injection_to_human
from app.services.kb_gaps import log_knowledge_gap
from app.utils.pii_redactor import redact_structure
from app.rag.retriever import retrieve_detailed

logger = logging.getLogger("deskpilot.agent")


def run_deskpilot_agent(
    ticket_id: str,
    options: Optional[Dict[str, Any]] = None,
    db: Optional[Session] = None
) -> Ticket:
    """
    Executes the autonomous DeskPilot agent turn on a ticket with manual tool calling,
    guardrails, trace logging, race-safety re-checks, error recovery, and WebSocket events.
    """
    options = options or {}
    close_db = False
    if db is None:
        db = SessionLocal()
        close_db = True

    force_send = options.get("forceSend") is True
    draft_only = options.get("draftOnly") is True

    ticket: Optional[Ticket] = None
    typing_started = False

    try:
        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
        if not ticket:
            raise ValueError(f"Ticket {ticket_id} not found.")

        policy_config = db.query(AgentPolicyConfig).filter(AgentPolicyConfig.id == 1).first()
        if not policy_config:
            policy_config = AgentPolicyConfig(
                id=1,
                auto_deploy_enabled=True,
                auto_refund_limit_inr=2500,
                thinking_level="HIGH",
                brand_voice="Warm, stylish, and efficient.",
                escalation_rules="Escalate on repeat dissatisfaction or amounts > limit."
            )

        # Draft-only or Review Mode without forceSend -> Copilot suggestion only (never auto-send)
        if draft_only or (not force_send and not policy_config.auto_deploy_enabled):
            generate_suggestion(ticket, db=db, broadcast=True)
            db.refresh(ticket)
            return ticket

        # Guardrail: If paused for human, make ZERO agent model calls
        if ticket.ai_paused_for_human and not force_send:
            logger.info(f"Ticket {ticket_id} is paused for human specialist. Skipping agent model run.")
            return ticket

        safe_broadcast(manager.broadcast_ticket_ai_typing(
            ticket.id,
            True,
            customer_id=ticket.customer_id,
            customer_email=ticket.customer_email,
        ))
        typing_started = True

        customer = db.query(Customer).filter(Customer.id == ticket.customer_id).first()
        orders = db.query(OrderRecord).filter(OrderRecord.customer_id == ticket.customer_id).all()
        messages = ticket.messages

        context = ToolContext(
            db=db,
            ticket_id=ticket.id,
            customer_id=ticket.customer_id,
            customer=customer,
            ticket=ticket,
            policy_config=policy_config
        )

        llm = get_llm_provider()
        system_instruction = build_system_instruction(db, policy_config)
        user_prompt = build_user_context_prompt(ticket, customer, orders, messages)

        contents = [
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=user_prompt)]
            )
        ]

        gen_config_kwargs = {
            "system_instruction": system_instruction,
            "tools": GEMINI_TOOLS,
            "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True)
        }
        config = types.GenerateContentConfig(**gen_config_kwargs)

        step_num = len(ticket.agent_traces) if ticket.agent_traces else 0
        final_reply = ""
        chips_this_run: List[Dict[str, str]] = []
        sources_count = 0
        read_tool_cache: Dict[str, Any] = {}
        called_tool_names: set[str] = set()

        max_attempts = 2
        for attempt in range(max_attempts):
            try:
                start_loop_time = time.time()
                timeout_seconds = 30.0

                for turn in range(6):
                    if time.time() - start_loop_time > timeout_seconds:
                        logger.warning(f"Agent turn hit 30s timeout on ticket {ticket_id}")
                        break

                    try:
                        response = llm.generate_agent_content(
                            contents=contents,
                            config=config
                        )
                    except NotImplementedError:
                        # Fallback for simplified test FakeLLMProviders implementing generate_chat
                        final_reply = (llm.generate_chat(
                            messages=[{"role": "user", "content": user_prompt}],
                            system_instruction=system_instruction,
                        ) or "").strip()
                        break

                    candidate = response.candidates[0] if getattr(response, "candidates", None) else None
                    candidate_content = candidate.content if candidate else None
                    function_calls = getattr(response, "function_calls", None)

                    if function_calls:
                        if candidate_content:
                            contents.append(candidate_content)

                        response_parts = []
                        for call in function_calls:
                            step_num += 1
                            call_name = call.name or "unknown_tool"
                            called_tool_names.add(call_name)
                            call_args = call.args or {}
                            if isinstance(call_args, str):
                                try:
                                    call_args = json.loads(call_args)
                                except Exception:
                                    call_args = {}
                            cache_key = f"{call_name}:{json.dumps(call_args, sort_keys=True)}"
                            if call_name in ("search_store_policy", "lookup_order", "lookup_customer_profile", "list_customer_orders") and cache_key in read_tool_cache:
                                result, status, chip = read_tool_cache[cache_key]
                            else:
                                result, status, chip = execute_d2c_tool(context, call_name, call_args, step_num)
                                if call_name in ("search_store_policy", "lookup_order", "lookup_customer_profile", "list_customer_orders"):
                                    read_tool_cache[cache_key] = (result, status, chip)

                            if chip:
                                chips_this_run.append(chip)
                            if call_name in ["search_store_policy", "read_policy_pdf", "lookup_order"]:
                                sources_count += 1

                            safe_tool_res = redact_structure(result)
                            response_parts.append(
                                types.Part.from_function_response(
                                    name=call_name,
                                    response={"result": safe_tool_res}
                                )
                            )

                        contents.append(types.Content(role="user", parts=response_parts))
                        continue

                    final_reply = (getattr(response, "text", None) or "").strip()
                    break

                break  # Successful execution

            except Exception as e:
                logger.warning(f"LLM call attempt {attempt+1}/{max_attempts} failed for ticket {ticket_id}: {e}")
                if attempt == max_attempts - 1:
                    logger.error(f"Agent failed after {max_attempts} attempts. Falling back gracefully.")
                    final_reply = (
                        "Thank you for contacting Threadora. Our autonomous assistant encountered a brief system delay, "
                        "so I have routed your ticket directly to Priya S. from our human specialist team to assist you immediately."
                    )
                    ticket.human_requested = True
                    ticket.human_requested_reason = f"System recovery fallback: {str(e)}"
                    ticket.ai_paused_for_human = True
                    ticket.status = "Human Requested"
                    ticket.priority = "P1"
                    ticket.priority_label = "Urgent"
                    context.escalated_by_tool = True

                    notif = AdminNotification(
                        id=f"NOTIF-{uuid.uuid4().hex[:6].upper()}",
                        ticket_id=ticket.id,
                        customer_name=customer.name if customer else "Customer",
                        severity="critical",
                        title=f"AI Turn Fallback: {ticket.id}",
                        reason=f"LLM failure on ticket {ticket.id}. Handed off to human specialist.",
                        read=False,
                        created_at=utc_now()
                    )
                    db.add(notif)
                    db.commit()
                    safe_broadcast(manager.broadcast_urgent_notification(serialize_notification(notif)))

        # Race Safety: Re-check paused flag from committed DB right before saving or sending!
        if not force_send and not context.escalated_by_tool:
            check_db = SessionLocal()
            try:
                fresh = check_db.query(Ticket).filter(Ticket.id == ticket_id).first()
                if fresh and fresh.ai_paused_for_human:
                    logger.info(f"Race safety: discarding in-flight AI reply for {ticket_id} because human agent took over mid-run.")
                    db.rollback()
                    db.expire_all()
                    return db.query(Ticket).filter(Ticket.id == ticket_id).first() or ticket
            finally:
                check_db.close()

        if not final_reply:
            final_reply = (
                "I have verified your account and updated your support ticket details. "
                "Please let us know if you need anything else or if you would like to speak directly with a human specialist."
            )

        # Security check: scan LLM reply text for prompt-injection / role-escalation payloads
        inj_flag, inj_phrase = detect_prompt_injection(final_reply)
        if inj_flag and inj_phrase:
            logger.warning("Prompt injection detected in LLM output on ticket %s: %s", ticket.id, inj_phrase)
            _escalate_injection_to_human(db, ticket.id, ticket.customer_id, inj_phrase)
            context.escalated_by_tool = True
            final_reply = "This seems like something our team should handle directly. Let me connect you with an agent."

        # Citation integrity check: strip fabricated [file, p. N] not retrieved in this turn
        if not context.escalated_by_tool:
            final_reply, _stripped_cits = validate_reply_citations(final_reply, context.retrieved_sources)
            if not final_reply:
                final_reply = (
                    "I have reviewed your request. Please let us know if you need additional details or would like to speak with a human specialist."
                )

        # Build deduplicated RAG sources list (only positive retrieval scores for UI Section)
        rag_sources_clean: List[Dict[str, Any]] = []
        seen_src_keys: set[tuple] = set()
        for src in context.retrieved_sources:
            sc = float(src.get("score") or 0.0)
            if sc <= 0.0:
                continue
            key = (src.get("fileName") or src.get("title"), src.get("pageNumber"))
            if key in seen_src_keys:
                continue
            seen_src_keys.add(key)
            rag_sources_clean.append({
                "fileName": src.get("fileName") or src.get("title") or "Policy",
                "title": src.get("title") or src.get("fileName") or "Policy",
                "pageNumber": src.get("pageNumber"),
                "section": src.get("section"),
                "score": round(sc, 2),
            })

        # Fallback gap detection & confidence band routing (Tasks 6 & 7)
        cust_msgs = [m.body for m in (ticket.messages or []) if m.role == "customer"]
        latest_q = (cust_msgs[-1] if cust_msgs else ticket.subject or "").strip()
        order_tools_ran = bool(called_tool_names & {
            "lookup_order", "sync_pending_payment", "issue_order_refund",
            "cancel_order", "initiate_exchange_or_return", "process_warranty_claim", "close_ticket"
        })

        if not context.escalated_by_tool and "search_store_policy" in called_tool_names and not order_tools_ran:
            top_rag_score = max((s["score"] for s in rag_sources_clean), default=0.0)
            band = evaluate_confidence_routing(top_rag_score, latest_q)
            if band["action"] == "escalate_human":
                final_reply = band["reply"]
                ticket.priority = "P2"
                ticket.priority_label = "High"
                ticket.topic = "Needs Human Review"
                ticket.human_requested = True
                ticket.human_requested_reason = f"Low RAG confidence ({top_rag_score:.2f}) on high-risk inquiry"
                ticket.ai_paused_for_human = True
                ticket.status = "Human Requested"
                context.escalated_by_tool = True
                db.add(AdminNotification(
                    id=f"NOTIF-{uuid.uuid4().hex[:6].upper()}",
                    ticket_id=ticket.id,
                    customer_name=customer.name if customer else ticket.customer_name,
                    severity="urgent",
                    title=f"Needs Human Review · {ticket.id}",
                    reason=f"Low confidence ({top_rag_score:.2f}) on high-risk inquiry.",
                    sentiment_score=ticket.sentiment_score,
                    read=False,
                    created_at=utc_now(),
                ))
            elif band["action"] == "answer_with_uncertainty" and rag_sources_clean:
                final_reply = apply_confidence_note(final_reply, top_rag_score)

        policy_or_action_tools = {
            "search_store_policy", "read_policy_pdf", "lookup_order",
            "sync_pending_payment", "issue_order_refund", "cancel_order",
            "initiate_exchange_or_return", "process_warranty_claim",
            "request_human_assistance", "close_ticket",
        }
        if not context.escalated_by_tool and not (called_tool_names & policy_or_action_tools):
            try:
                if len(latest_q) >= 12 and ("?" in latest_q or any(
                    kw in latest_q.lower()
                    for kw in ("do you", "does ", "what ", "how ", "can i", "policy", "kya ", "kaise", "offer", "accept")
                )):
                    gap_res = retrieve_detailed(latest_q, k=4)
                    if gap_res.get("answerable") is False:
                        log_knowledge_gap(
                            question=latest_q,
                            normalized_question=gap_res.get("normalized_query") or latest_q,
                            language=gap_res.get("detected_language") or "english",
                            ticket_id=ticket.id,
                            db=db,
                        )
            except Exception as ge:
                logger.debug(f"Fallback gap check ignored error: {ge}")

        now = utc_now()
        ticket.updated_at = now
        ticket.ai_suggested_reply = None
        ticket.ai_suggested_citations_json = None
        if not ticket.human_requested and not ticket.pending_approval_json:
            ticket.status = "AI Handled"

        msg_id = f"MSG-{uuid.uuid4().hex[:6].upper()}"
        agent_msg = Message(
            id=msg_id,
            ticket_id=ticket.id,
            role="gemini_agent",
            author_name="DeskPilot AI",
            body=final_reply,
            tool_chips_json=json.dumps(chips_this_run) if chips_this_run else None,
            citations_json=json.dumps(rag_sources_clean) if rag_sources_clean else None,
            created_at=now
        )
        db.add(agent_msg)
        db.commit()
        db.refresh(ticket)

        # Broadcast live updates
        safe_broadcast(manager.broadcast_message_created(
            ticket.id,
            serialize_message(agent_msg),
            customer_id=ticket.customer_id,
            customer_email=ticket.customer_email,
        ))
        safe_broadcast(manager.broadcast_ticket_updated(
            ticket.id,
            serialize_ticket(ticket),
            customer_id=ticket.customer_id,
            customer_email=ticket.customer_email,
        ))

        # If escalated by tool during this run, draft a copilot suggestion for the human specialist
        if context.escalated_by_tool:
            generate_suggestion(ticket, db=db, broadcast=True)
            db.refresh(ticket)

        return ticket

    finally:
        if typing_started and ticket is not None:
            safe_broadcast(manager.broadcast_ticket_ai_typing(
                ticket.id,
                False,
                customer_id=ticket.customer_id,
                customer_email=ticket.customer_email,
            ))
        if close_db:
            db.close()


async def run_ticket_ai_async(
    ticket_id: str,
    options: Optional[Dict[str, Any]] = None,
) -> Optional[Ticket]:
    """
    Async per-ticket locked entrypoint used by FastAPI handlers.
    Serializes concurrent AI/copilot turns per ticket and keeps the event loop non-blocking
    so concurrent takeover PATCHes can commit mid-flight.
    """
    options = options or {}
    force_send = options.get("forceSend") is True
    draft_only = options.get("draftOnly") is True

    async with get_ticket_lock(ticket_id):
        # Check current state cleanly before deciding whether to run agent or copilot
        check_db = SessionLocal()
        try:
            t = check_db.query(Ticket).filter(Ticket.id == ticket_id).first()
            if not t:
                return None
            cfg = check_db.query(AgentPolicyConfig).filter(AgentPolicyConfig.id == 1).first()
            auto_deploy = cfg.auto_deploy_enabled if cfg else True
            is_paused = bool(t.ai_paused_for_human)
        finally:
            check_db.close()

        if draft_only or (not force_send and (is_paused or not auto_deploy)):
            # Paused for human or Review Mode -> zero agent model calls; generate copilot suggestion
            await generate_suggestion_async(ticket_id, broadcast=True)
        else:
            await asyncio.to_thread(run_deskpilot_agent, ticket_id, options, None)

        res_db = SessionLocal()
        try:
            return res_db.query(Ticket).filter(Ticket.id == ticket_id).first()
        finally:
            res_db.close()
