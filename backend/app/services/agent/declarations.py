from google.genai import types

FUNCTION_DECLARATIONS = [
    types.FunctionDeclaration(
        name="lookup_customer_profile",
        description="Retrieve D2C customer profile, segment, lifetime value, shipping address, and recent orders.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={}
        )
    ),
    types.FunctionDeclaration(
        name="lookup_order",
        description="Look up a specific D2C order (#VN-XXXX) to check paymentStatus, orderStatus, items, and trackingCode.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "orderId": types.Schema(type=types.Type.STRING, description="Order number such as #VN-2841")
            }
        )
    ),
    types.FunctionDeclaration(
        name="list_customer_orders",
        description="List all past and current orders for the customer.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={}
        )
    ),
    types.FunctionDeclaration(
        name="search_store_policy",
        description="Search Threadora store policies and uploaded PDF knowledge base articles for shipping, payment sync, duplicate refunds, size exchanges, return labels, cancellations, warranties, and escalation.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "query": types.Schema(type=types.Type.STRING, description="Search topic or keywords")
            },
            required=["query"]
        )
    ),
    types.FunctionDeclaration(
        name="read_policy_pdf",
        description="Directly inspect an uploaded PDF store policy document by Knowledge Base article ID (e.g. KB-PDF-01) to answer a specific clause or exception from the PDF.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "articleId": types.Schema(type=types.Type.STRING, description="Knowledge base article ID e.g. KB-PDF-01"),
                "question": types.Schema(type=types.Type.STRING, description="Specific question or clause to verify")
            },
            required=["articleId"]
        )
    ),
    types.FunctionDeclaration(
        name="sync_pending_payment",
        description="Resolve a gateway payment sync delay on an order stuck in 'Payment Deducted (Pending Sync)' so it moves to Confirmed.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "orderId": types.Schema(type=types.Type.STRING, description="Order number e.g. #VN-2846")
            },
            required=["orderId"]
        )
    ),
    types.FunctionDeclaration(
        name="issue_order_refund",
        description="Issue a refund on an order in INR after strict policy eligibility validation. Executes immediately if eligible and at or below autoRefundLimitInr; creates Pending Approval if over limit; returns blocked if ineligible under store policy.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "orderId": types.Schema(type=types.Type.STRING, description="Order number e.g. #VN-2845"),
                "amountInr": types.Schema(type=types.Type.NUMBER, description="Refund amount in INR"),
                "reasonCode": types.Schema(
                    type=types.Type.STRING,
                    description="Mandatory policy eligibility reason code",
                    enum=[
                        "cancel_before_shipping",
                        "duplicate_charge",
                        "payment_deducted_failed",
                        "damaged_or_defective_48h",
                        "return_approved_received",
                    ],
                ),
                "reason": types.Schema(type=types.Type.STRING, description="Clear refund reason")
            },
            required=["orderId", "amountInr", "reasonCode", "reason"]
        )
    ),
    types.FunctionDeclaration(
        name="initiate_exchange_or_return",
        description="Initiate a free 14-day size exchange or generate a prepaid return label for a delivered order.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "orderId": types.Schema(type=types.Type.STRING, description="Order number e.g. #VN-2839"),
                "action": types.Schema(type=types.Type.STRING, description="Either 'exchange' or 'return_label'"),
                "targetSize": types.Schema(type=types.Type.STRING, description="New garment size if action is 'exchange'")
            },
            required=["orderId", "action"]
        )
    ),
    types.FunctionDeclaration(
        name="cancel_order",
        description="Cancel an order under Order Cancellation Policy if it is in Payment Pending, Confirmed, or Packed status and trigger full refund.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "orderId": types.Schema(type=types.Type.STRING, description="Order number e.g. #VN-2841"),
                "reason": types.Schema(type=types.Type.STRING, description="Cancellation reason")
            },
            required=["orderId"]
        )
    ),
    types.FunctionDeclaration(
        name="process_warranty_claim",
        description="Approve and dispatch a free warranty replacement under Warranty Policy for delivered orders with craftsmanship or stitching defects.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "orderId": types.Schema(type=types.Type.STRING, description="Order number e.g. #VN-2839"),
                "defectDescription": types.Schema(type=types.Type.STRING, description="Verified defect description")
            },
            required=["orderId", "defectDescription"]
        )
    ),
    types.FunctionDeclaration(
        name="request_human_assistance",
        description="Immediately hand off the conversation to human specialist Priya S. and pause further automated AI replies.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "reason": types.Schema(type=types.Type.STRING, description="Concise reason why human assistance is requested")
            },
            required=["reason"]
        )
    ),
    types.FunctionDeclaration(
        name="close_ticket",
        description="Close the ticket as Resolved (resolved_by=ai) ONLY when the customer explicitly confirms the issue is solved and no refund/action is pending approval.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "customerConfirmed": types.Schema(type=types.Type.BOOLEAN, description="Must be true only when customer confirmed the issue is resolved"),
                "resolutionSummary": types.Schema(type=types.Type.STRING, description="Brief summary of resolution")
            },
            required=["customerConfirmed"]
        )
    ),
    types.FunctionDeclaration(
        name="update_ticket_status",
        description="Update ticket topic, priority (P1, P2, P3), and status (Open, AI Handled, Human Requested, Pending Approval, Resolved).",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "topic": types.Schema(type=types.Type.STRING, description="Topic label"),
                "priority": types.Schema(type=types.Type.STRING, description="P1, P2, or P3"),
                "status": types.Schema(type=types.Type.STRING, description="Ticket status")
            }
        )
    )
]

GEMINI_TOOLS = [types.Tool(function_declarations=FUNCTION_DECLARATIONS)]
