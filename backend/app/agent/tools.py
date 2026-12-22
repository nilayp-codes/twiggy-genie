"""Which tools the model is offered.

The model gets the MCP tools exactly as `tools/list` describes them, minus the two that move money
or state irreversibly (`place_order`, `cancel_order`: code calls those, see gate.py), plus one local
tool, `request_cancel`, so it can start a cancellation without being able to finish it.
"""

from typing import Any

from app.agent.mcp_client import ToolSpec

WITHHELD = frozenset({"place_order", "cancel_order"})
CART_CHANGING = frozenset({"add_to_cart", "update_cart_item"})
CART_RESULTS = frozenset({"add_to_cart", "update_cart_item", "view_cart"})

REQUEST_CANCEL = ToolSpec(
    name="request_cancel",
    description=(
        "Start cancelling an order the user asked to cancel. This does NOT cancel it: the system will "
        "ask the user to confirm and cancels only after a clear yes. Use the order_id from the order "
        "the user placed. Do not tell the user it is cancelled."
    ),
    input_schema={
        "type": "object",
        "properties": {"order_id": {"type": "string", "description": "The order id, as shown when the order was placed."}},
        "required": ["order_id"],
    },
)


def to_llm_tool(spec: ToolSpec) -> dict[str, Any]:
    return {"type": "function", "function": {"name": spec.name, "description": spec.description, "parameters": spec.input_schema}}


def tools_for_model(specs: list[ToolSpec]) -> list[dict[str, Any]]:
    """MCP tools from tools/list (withheld ones removed) plus request_cancel, in the LLM tool format."""
    offered = [s for s in specs if s.name not in WITHHELD]
    return [to_llm_tool(s) for s in [*offered, REQUEST_CANCEL]]
