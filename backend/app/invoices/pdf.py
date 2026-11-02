"""Select a bundled, versioned layout without changing invoice facts."""

from collections.abc import Callable
from dataclasses import dataclass

from app.errors import ApiError
from app.invoices.templates.standard_v1 import render_invoice as render_standard


@dataclass(frozen=True)
class InvoiceTemplate:
    id: str
    version: int
    name: str
    render: Callable


# Add a layout here and widen the input schema's allowed template IDs when shipping it.
# Keep old versions available: existing invoices retain their saved template/version.
TEMPLATES = {
    ("standard-v1", 1): InvoiceTemplate("standard-v1", 1, "Standard", render_standard)
}


def render_invoice(invoice, images=None, *, template_id=None) -> bytes:
    selected_id = template_id or invoice["template_id"]
    version = (
        max((version for name, version in TEMPLATES if name == selected_id), default=0)
        if template_id is not None
        else invoice["template_version"]
    )
    template = TEMPLATES.get((selected_id, version))
    if template is None:
        raise ApiError(422, "UNKNOWN_TEMPLATE", "Select an available invoice template.")
    return template.render(invoice, images)
