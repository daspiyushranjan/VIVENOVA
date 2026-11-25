from pydantic import BaseModel, EmailStr
from typing import Optional, List, Dict, Any

class LoginRequest(BaseModel):
    email: str
    password: str

class RegisterRequest(BaseModel):
    name: str
    email: str
    password: str
    address: Optional[str] = None

class CreateTicketRequest(BaseModel):
    subject: str
    message: str
    orderId: Optional[str] = None
    topic: Optional[str] = None

class ReplyTicketRequest(BaseModel):
    body: str

class UpdateTicketRequest(BaseModel):
    status: Optional[str] = None
    priority: Optional[str] = None
    topic: Optional[str] = None
    aiPausedForHuman: Optional[bool] = None
    assignedTo: Optional[str] = None

class RequestHumanRequest(BaseModel):
    reason: Optional[str] = None

class RunAiRequest(BaseModel):
    mode: Optional[str] = "auto"  # 'auto', 'draft', 'send'

class ApproveSuggestedRequest(BaseModel):
    editedBody: Optional[str] = None

class ApprovalDecisionRequest(BaseModel):
    decision: str  # 'approve' | 'decline'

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
