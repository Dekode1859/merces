from decimal import ROUND_HALF_UP, Decimal, localcontext


def money(value: Decimal) -> str:
    with localcontext() as context:
        context.prec = 40
        return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def calculate(lines: list[dict], tax: dict, supplier_state: str | None = None):
    """Round each line to two decimals; invoice-wide tax rounds once, half up."""
    with localcontext() as context:
        context.prec = 40
        result = []
        for index, line in enumerate(lines, 1):
            amount = Decimal(line.get("quantity_value") or "0") * Decimal(
                line.get("unit_rate") or "0"
            )
            result.append({**line, "position": index, "line_total": money(amount)})
        subtotal = sum((Decimal(line["line_total"]) for line in result), Decimal(0))
        tax_total = (
            Decimal(money(subtotal * Decimal(tax.get("rate") or "0") / 100))
            if tax["enabled"]
            else Decimal(0)
        )
        components = {"cgst": "0.00", "sgst": "0.00", "igst": "0.00"}
        if tax["enabled"]:
            if supplier_state and supplier_state == tax.get("place_of_supply"):
                half = Decimal(money(tax_total / 2))
                components.update(cgst=money(half), sgst=money(tax_total - half))
            else:
                components["igst"] = money(tax_total)
        payable_tax = Decimal(0) if tax.get("reverse_charge") else tax_total
        return result, {
            "subtotal": money(subtotal),
            "taxable_total": money(subtotal),
            "tax_total": money(tax_total),
            "grand_total": money(subtotal + payable_tax),
            "tax_components": components,
        }
