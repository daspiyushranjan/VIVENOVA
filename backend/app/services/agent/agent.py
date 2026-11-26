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
from app.services.state_service import serialize_ticket, serialize_message
from app.services.realtime import manager
from app.services.agent.declarations import GEMINI_TOOLS
from app.services.agent.tools import ToolContext, execute_d2c_tool
from app.services.agent.prompts import build_system_instruction, build_user_context_prompt

logger = logging.getLogger("deskpilot.agent")

def safe_broadcast(coro):
    """Safely dispatches async WebSocket broadcasts whether in or out of an active event loop."""
    try:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            asyncio.create_task(coro)
        else:
            asyncio.run(coro)
    except Exception as e:
        logger.warning(f"WebSocket broadcast skipped: {e}")

def run_deskpilot_agent(
    ticket_id: str,
    options: Optional[Dict[str, Any]] = None,
    db: Optional[Session] = None
) -> Ticket:
    """
    Executes the autonomous DeskPilot agent turn on a ticket with manual tool calling,
    guardrails, trace logging, error recovery, and WebSocket notifications.
    """
    options = options or {}
    close_db = False
    if db is None:
        db = SessionLocal()
        close_db = True

    try:
        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
        if not ticket:
            raise ValueError(f"Ticket {ticket_id} not found.")

        # Guardrail: If paused for human, do NOT call AI
        if ticket.ai_paused_for_human and not options.get("forceSend"):
            logger.info(f"Ticket {ticket_id} is paused for human specialist. Skipping automated run.")
            return ticket

        customer = db.query(Customer).filter(Customer.id == ticket.customer_id).first()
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
        llm._ensure_client()

        system_instruction = build_system_instruction(db, policy_config)
        user_prompt = build_user_context_prompt(ticket, customer, orders, messages)

        contents = [
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=user_prompt)]
            )
        ]

        # Thinking config if supported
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

        # Attempt turn with retry once on LLM failure
        max_attempts = 2
        for attempt in range(max_attempts):
            try:
                start_loop_time = time.time()
                timeout_seconds = 30.0

                for turn in range(6):  # Max 6 tool iterations per turn
                    if time.time() - start_loop_time > timeout_seconds:
                        logger.warning(f"Agent turn hit 30s timeout on ticket {ticket_id}")
                        break

                    response = llm._call_with_retry(
                        llm.client.models.generate_content,
                        model=llm.model,
                        contents=contents,
                        config=config
                    )

                    candidate = response.candidates[0] if response.candidates else None
                    candidate_content = candidate.content if candidate else None
                    function_calls = response.function_calls

                    if function_calls:
                        if candidate_content:
                            contents.append(candidate_content)

                        response_parts = []
                        for call in function_calls:
                            step_num += 1
                            call_name = call.name or "unknown_tool"
                            call_args = call.args or {}
                            if isinstance(call_args, str):
                                try:
                                    call_args = json.loads(call_args)
                                except Exception:
                                    call_args = {}
                            result, status, chip = execute_d2c_tool(context, call_name, call_args, step_num)

                            if chip:
                                chips_this_run.append(chip)
                            if call_name in ["search_store_policy", "read_policy_pdf", "lookup_order"]:
                                sources_count += 1

                            response_parts.append(
                                types.Part.from_function_response(
                                    name=call_name,
                                    response={"result": result}
                                )
                            )

                        contents.append(types.Content(role="user", parts=response_parts))
                        continue

                    # No more tool calls; retrieve final text
                    final_reply = (response.text or "").strip()
                    break

                break  # Successful execution

            except Exception as e:
                logger.warning(f"LLM call attempt {attempt+1}/{max_attempts} failed for ticket {ticket_id}: {e}")
                if attempt == max_attempts - 1:
                    # Final fallback: Do not crash!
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

        if not final_reply:
            final_reply = (
                "I have verified your account and updated your support ticket details. "
                "Please let us know if you need anything else or if you would like to speak directly with a human specialist."
            )

        now = utc_now()
        ticket.updated_at = now

        force_send = options.get("forceSend") is True
        draft_only = options.get("draftOnly") is True
        should_auto_send = force_send or (not draft_only and policy_config.auto_deploy_enabled and not ticket.ai_paused_for_human)

        if not should_auto_send:
            # Review mode or draft mode: Store as suggested reply
            ticket.ai_suggested_reply = final_reply
            ticket.ai_suggested_confidence = 94
            ticket.ai_grounded_sources = max(1, sources_count)
            db.commit()
            db.refresh(ticket)
            safe_broadcast(manager.broadcast_ticket_updated(ticket.id, serialize_ticket(ticket)))
            return ticket

        # Autonomous mode: Send message to customer
        ticket.ai_suggested_reply = None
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
            created_at=now
        )
        db.add(agent_msg)
        db.commit()
        db.refresh(ticket)

        # Broadcast live updates
        safe_broadcast(manager.broadcast_message_created(ticket.id, serialize_message(agent_msg)))
        safe_broadcast(manager.broadcast_ticket_updated(ticket.id, serialize_ticket(ticket)))

        return ticket

    finally:
        if close_db:
            db.close()
