from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any

class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=256)

class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=4, max_length=256)
    address: Optional[str] = Field(None, max_length=500)

class CreateTicketRequest(BaseModel):
    subject: str = Field(..., min_length=1, max_length=255)
    message: str = Field(..., min_length=1, max_length=4000)
    orderId: Optional[str] = Field(None, max_length=64)
    topic: Optional[str] = Field(None, max_length=128)

class ReplyTicketRequest(BaseModel):
    body: str = Field(..., min_length=1, max_length=4000)

class UpdateTicketRequest(BaseModel):
    status: Optional[str] = Field(None, max_length=32)
    priority: Optional[str] = Field(None, max_length=16)
    topic: Optional[str] = Field(None, max_length=128)
    aiPausedForHuman: Optional[bool] = None
    assignedTo: Optional[str] = Field(None, max_length=128)

class RequestHumanRequest(BaseModel):
    reason: Optional[str] = Field(None, max_length=1000)

class RunAiRequest(BaseModel):
    mode: Optional[str] = "auto"  # 'auto', 'draft', 'send'

class ApproveSuggestedRequest(BaseModel):
    editedBody: Optional[str] = Field(None, max_length=4000)

class ApprovalDecisionRequest(BaseModel):
    decision: str  # 'approve' | 'decline'

class SubmitCsatRequest(BaseModel):
    score: int = Field(..., ge=1, le=5)
    comment: Optional[str] = Field(None, max_length=500)

class OrderItemInput(BaseModel):
    productId: str
    size: str
    quantity: int

class PlaceOrderRequest(BaseModel):
    items: List[OrderItemInput]

class UpdatePolicyRequest(BaseModel):
    autoDeployEnabled: Optional[bool] = None
    autoRefundLimitInr: Optional[int] = None
    thinkingLevel: Optional[str] = None
    brandVoice: Optional[str] = None
    escalationRules: Optional[str] = None

class CreateKbRequest(BaseModel):
    title: str
    category: str
    summary: str
    content: str

class UpdateKbRequest(BaseModel):
    title: Optional[str] = None
    category: Optional[str] = None
    summary: Optional[str] = None
    content: Optional[str] = None

class UploadPdfKbRequest(BaseModel):
    fileName: str
    pdfBase64: str
    title: Optional[str] = None
    category: Optional[str] = None

class CreateCompanyPolicyRequest(BaseModel):
    title: str
    summary: str
    content: str
    enabledForAutomation: Optional[bool] = True

class UpdateCompanyPolicyRequest(BaseModel):
    title: Optional[str] = None
    summary: Optional[str] = None
    content: Optional[str] = None
    enabledForAutomation: Optional[bool] = None

class ProcessRefundRequest(BaseModel):
    idempotency_key: str = Field(..., min_length=1, max_length=128)
    amountInr: int = Field(..., gt=0)
    reasonCode: Optional[str] = Field("DUPLICATE_CHARGE", max_length=64)
    reason: Optional[str] = Field(None, max_length=500)
    ticketId: Optional[str] = Field(None, max_length=64)

class UpdateOrderRequest(BaseModel):
    idempotency_key: str = Field(..., min_length=1, max_length=128)
    orderStatus: Optional[str] = Field(None, max_length=64)
    paymentStatus: Optional[str] = Field(None, max_length=64)
    trackingCode: Optional[str] = Field(None, max_length=64)

class CancelOrderRequest(BaseModel):
    reason: Optional[str] = Field(None, max_length=500)
    idempotency_key: Optional[str] = Field(None, max_length=128)
