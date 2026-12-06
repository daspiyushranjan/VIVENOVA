from datetime import datetime, timezone
from sqlalchemy import (
    Column, String, Integer, Boolean, Text, DateTime, ForeignKey
)
from sqlalchemy.orm import relationship
from app.database import Base

def utc_now():
    return datetime.now(timezone.utc)

class User(Base):
    __tablename__ = "users"

    id = Column(String(64), primary_key=True)
    name = Column(String(128), nullable=False)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(32), nullable=False)  # 'admin', 'agent', 'customer'
    customer_id = Column(String(64), ForeignKey("customers.id"), nullable=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    customer = relationship("Customer", back_populates="user", uselist=False)


class Customer(Base):
    __tablename__ = "customers"

    id = Column(String(64), primary_key=True)
    name = Column(String(128), nullable=False)
    email = Column(String(255), unique=True, nullable=False, index=True)
    segment = Column(String(32), default="New", nullable=False)  # 'VIP', 'Returning', 'New'
    orders_count = Column(Integer, default=0, nullable=False)
    lifetime_value_inr = Column(Integer, default=0, nullable=False)
    last_order_label = Column(String(64), default="None", nullable=False)
    address = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    user = relationship("User", back_populates="customer", uselist=False)
    orders = relationship("OrderRecord", back_populates="customer")
    tickets = relationship("Ticket", back_populates="customer")


class Product(Base):
    __tablename__ = "products"

    id = Column(String(64), primary_key=True)
    sku = Column(String(64), nullable=False)
    name = Column(String(128), nullable=False)
    category = Column(String(64), nullable=False)  # 'Knitwear', 'Shirts', 'Outerwear', 'Accessories'
    price_inr = Column(Integer, nullable=False)
    description = Column(Text, nullable=False)
    fabric = Column(String(128), nullable=False)
    sizes_json = Column(Text, nullable=False)  # JSON array string e.g. ["S", "M", "L", "XL"]
    image_url = Column(String(255), nullable=False)
    in_stock = Column(Boolean, default=True, nullable=False)


class OrderRecord(Base):
    __tablename__ = "orders"

    id = Column(String(64), primary_key=True)  # e.g. '#VN-2841'
    customer_id = Column(String(64), ForeignKey("customers.id"), nullable=False, index=True)
    customer_email = Column(String(255), nullable=False)
    customer_name = Column(String(128), nullable=False)
    total_inr = Column(Integer, nullable=False)
    payment_status = Column(String(64), nullable=False)
    order_status = Column(String(64), nullable=False)
    tracking_code = Column(String(64), nullable=True)
    refunded_inr = Column(Integer, nullable=True)
    refund_reason = Column(Text, nullable=True)
    refunded_at = Column(DateTime, nullable=True)
    placed_at = Column(DateTime, default=utc_now, nullable=False)
    items_json = Column(Text, nullable=False)  # JSON array of OrderItem

    customer = relationship("Customer", back_populates="orders")


class Ticket(Base):
    __tablename__ = "tickets"

    id = Column(String(64), primary_key=True)  # e.g. 'VN-3842'
    subject = Column(String(255), nullable=False)
    topic = Column(String(128), nullable=False)
    order_id = Column(String(64), nullable=True, index=True)
    customer_id = Column(String(64), ForeignKey("customers.id"), nullable=False, index=True)
    customer_name = Column(String(128), nullable=False)
    customer_email = Column(String(255), nullable=False, index=True)
    priority = Column(String(16), default="P3", nullable=False)  # 'P1', 'P2', 'P3'
    priority_label = Column(String(32), default="Normal", nullable=False)  # 'Urgent', 'High', 'Normal'
    status = Column(String(32), default="Open", nullable=False)  # 'Open', 'AI Handled', 'Human Requested', etc.
    sla_due_at = Column(DateTime, nullable=False)
    assigned_to = Column(String(128), default="Priya S.", nullable=False)
    sentiment_score = Column(Integer, nullable=True)
    sentiment_label = Column(String(32), nullable=True)  # 'Critical', 'Frustrated', 'Neutral', 'Satisfied'
    sentiment_reason = Column(Text, nullable=True)
    human_requested = Column(Boolean, default=False, nullable=False)
    human_requested_reason = Column(Text, nullable=True)
    ai_paused_for_human = Column(Boolean, default=False, nullable=False)
    ai_suggested_reply = Column(Text, nullable=True)
    ai_suggested_confidence = Column(Integer, nullable=True)
    ai_grounded_sources = Column(Integer, default=0, nullable=False)
    ai_suggested_citations_json = Column(Text, nullable=True)
    pending_approval_json = Column(Text, nullable=True)
    topic_locked = Column(Boolean, default=False, nullable=False)
    priority_locked = Column(Boolean, default=False, nullable=False)
    triage_summary = Column(Text, nullable=True)
    sla_warning_sent = Column(Boolean, default=False, nullable=False)
    sla_breached_sent = Column(Boolean, default=False, nullable=False)
    resolved_at = Column(DateTime, nullable=True)
    resolved_by = Column(String(32), nullable=True)  # 'ai' | 'human'
    csat_score = Column(Integer, nullable=True)  # 1-5
    csat_comment = Column(Text, nullable=True)
    csat_at = Column(DateTime, nullable=True)
    is_historical = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    updated_at = Column(DateTime, default=utc_now, nullable=False)

    customer = relationship("Customer", back_populates="tickets")
    messages = relationship("Message", back_populates="ticket", cascade="all, delete-orphan", order_by="Message.created_at")
    agent_traces = relationship("AgentTrace", back_populates="ticket", cascade="all, delete-orphan", order_by="AgentTrace.step_number")
    events = relationship("TicketEvent", back_populates="ticket", cascade="all, delete-orphan", order_by="TicketEvent.created_at")


class Message(Base):
    __tablename__ = "messages"

    id = Column(String(64), primary_key=True)
    ticket_id = Column(String(64), ForeignKey("tickets.id"), nullable=False, index=True)
    role = Column(String(32), nullable=False)  # 'customer', 'gemini_agent', 'admin'
    author_name = Column(String(128), nullable=False)
    body = Column(Text, nullable=False)
    tool_chips_json = Column(Text, nullable=True)  # JSON array of { toolName, label }
    citations_json = Column(Text, nullable=True)  # JSON array of { fileName, title, pageNumber, section, score }
    created_at = Column(DateTime, default=utc_now, nullable=False)

    ticket = relationship("Ticket", back_populates="messages")


class AgentTrace(Base):
    __tablename__ = "agent_traces"

    id = Column(String(64), primary_key=True)
    ticket_id = Column(String(64), ForeignKey("tickets.id"), nullable=False, index=True)
    step_number = Column(Integer, nullable=False)
    tool_name = Column(String(128), nullable=False)
    arguments_json = Column(Text, nullable=False)
    result_json = Column(Text, nullable=False)
    status = Column(String(32), default="completed", nullable=False)  # 'completed', 'blocked', 'failed'
    duration_ms = Column(Integer, default=0, nullable=False)
    timestamp = Column(DateTime, default=utc_now, nullable=False)

    ticket = relationship("Ticket", back_populates="agent_traces")


class TicketEvent(Base):
    __tablename__ = "ticket_events"

    id = Column(String(64), primary_key=True)
    ticket_id = Column(String(64), ForeignKey("tickets.id"), nullable=False, index=True)
    event_type = Column(String(32), nullable=False)  # 'created', 'triaged', 'routed', 'escalated', 'sla_warning', 'sla_breached', 'resolved'
    reason = Column(Text, nullable=True)
    actor = Column(String(128), default="system", nullable=False)  # 'system', 'gemini', 'agent'
    created_at = Column(DateTime, default=utc_now, nullable=False)

    ticket = relationship("Ticket", back_populates="events")


class KnowledgeArticle(Base):
    __tablename__ = "knowledge_articles"

    id = Column(String(64), primary_key=True)  # e.g. 'KB-01'
    title = Column(String(255), nullable=False)
    category = Column(String(64), nullable=False)
    summary = Column(Text, nullable=False)
    content = Column(Text, nullable=False)
    source_type = Column(String(32), default="manual", nullable=False)  # 'manual', 'pdf'
    pdf_file_name = Column(String(255), nullable=True)
    pdf_stored_path = Column(String(255), nullable=True)
    pdf_size_bytes = Column(Integer, nullable=True)
    version = Column(Integer, default=1, nullable=False)
    updated_at = Column(DateTime, default=utc_now, nullable=False)

    versions = relationship("KnowledgeArticleVersion", cascade="all, delete-orphan")


class KnowledgeArticleVersion(Base):
    __tablename__ = "kb_article_versions"

    id = Column(String(64), primary_key=True)
    article_id = Column(String(64), ForeignKey("knowledge_articles.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    title = Column(String(255), nullable=False)
    category = Column(String(64), default="General Policy", nullable=False)
    summary = Column(Text, default="", nullable=False)
    content = Column(Text, nullable=False)
    pdf_stored_path = Column(String(255), nullable=True)
    pdf_file_name = Column(String(255), nullable=True)
    pdf_size_bytes = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    created_by = Column(String(128), default="system", nullable=False)
    change_note = Column(Text, nullable=True)


class KnowledgeGap(Base):
    __tablename__ = "kb_gaps"

    id = Column(String(64), primary_key=True)
    question = Column(Text, nullable=False)
    normalized_question = Column(Text, nullable=False)
    language = Column(String(32), default="english", nullable=False)
    ticket_id = Column(String(64), nullable=True, index=True)
    embedding_json = Column(Text, nullable=True)
    first_seen = Column(DateTime, default=utc_now, nullable=False)
    last_seen = Column(DateTime, default=utc_now, nullable=False)
    count = Column(Integer, default=1, nullable=False)
    status = Column(String(32), default="open", nullable=False)  # 'open', 'resolved', 'dismissed'


class IdempotencyLog(Base):
    __tablename__ = "idempotency_log"

    key = Column(String(128), primary_key=True)
    endpoint = Column(String(128), nullable=False)
    result_json = Column(Text, nullable=False)
    created_at = Column(DateTime, default=utc_now, nullable=False)


class CompanyPolicy(Base):
    __tablename__ = "company_policies"

    id = Column(String(64), primary_key=True)  # e.g. 'POL-01'
    title = Column(String(255), nullable=False)
    summary = Column(Text, nullable=False)
    content = Column(Text, nullable=False)
    enabled_for_automation = Column(Boolean, default=True, nullable=False)
    updated_at = Column(DateTime, default=utc_now, nullable=False)


class AdminNotification(Base):
    __tablename__ = "admin_notifications"

    id = Column(String(64), primary_key=True)
    ticket_id = Column(String(64), ForeignKey("tickets.id"), nullable=False)
    customer_name = Column(String(128), nullable=False)
    severity = Column(String(32), default="urgent", nullable=False)  # 'critical', 'urgent'
    title = Column(String(255), nullable=False)
    reason = Column(Text, nullable=False)
    sentiment_score = Column(Integer, nullable=True)
    read = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=utc_now, nullable=False)


class AgentPolicyConfig(Base):
    __tablename__ = "agent_policy_config"

    id = Column(Integer, primary_key=True, default=1)
    auto_deploy_enabled = Column(Boolean, default=True, nullable=False)
    auto_refund_limit_inr = Column(Integer, default=2500, nullable=False)
    thinking_level = Column(String(16), default="HIGH", nullable=False)  # 'LOW', 'MEDIUM', 'HIGH'
    brand_voice = Column(Text, nullable=False)
    escalation_rules = Column(Text, nullable=False)
