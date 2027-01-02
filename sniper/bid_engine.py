from dataclasses import dataclass
from typing import Literal


@dataclass
class BidEvaluation:
    expected_exit_price: float
    exit_channel: str
    selling_fee: float
    net_payout: float
    target_profit: float
    max_landed_cost: float
    max_bid: float
    headroom: float
    projected_profit_at_max_bid: float
    actionable: bool
    skip_reason: str | None = None


def calc_psa_vault_fee(sale_price: float) -> float:
    """Whole-price PSA Vault eBay consignment fee tiers."""
    if sale_price <= 0:
        return 0.0
    if sale_price < 100.0:
        return round(sale_price * 0.13 + 3.00, 2)
    if sale_price < 500.0:
        return round(sale_price * 0.13, 2)
    if sale_price < 1000.0:
        return round(sale_price * 0.12, 2)
    if sale_price < 2500.0:
        return round(sale_price * 0.10, 2)
    if sale_price < 5000.0:
        return round(sale_price * 0.09, 2)
    return round(sale_price * 0.07, 2)


def calc_ebay_store_net_payout(
    sale_price: float,
    is_store: bool = True,
    promoted_pct: float = 2.0,
    buyer_pays_shipping: bool = True,
    outbound_slab_postage: float = 7.00,
    handling_fee: float = 2.00,
    sales_tax_pct: float = 7.5,
) -> tuple[float, float]:
    """
    Matches app.py's exact eBay Store math.
    Returns (total_fees, net_proceeds).
    """
    if sale_price <= 0:
        return 0.0, 0.0

    buyer_ship_charged = (outbound_slab_postage + handling_fee) if buyer_pays_shipping else handling_fee
    pre_tax_total = sale_price + buyer_ship_charged
    fee_basis = pre_tax_total * (1.0 + (sales_tax_pct / 100.0))

    threshold = 2500.0 if is_store else 7500.0
    rate = 0.1235 if is_store else 0.1325
    fvf = (min(fee_basis, threshold) * rate) + (max(0.0, fee_basis - threshold) * 0.0235)
    per_order = 0.30 if pre_tax_total <= 10.0 else 0.40
    promoted = fee_basis * (promoted_pct / 100.0)
    total_fees = round(fvf + per_order + promoted, 2)
    net_proceeds = round(pre_tax_total - total_fees - outbound_slab_postage, 2)
    return total_fees, net_proceeds


def evaluate_max_bid(
    median_comp: float,
    comp_count: int,
    current_bid: float,
    inbound_shipping: float,
    exit_channel: Literal["psa_vault", "ebay_store"] = "psa_vault",
    target_net_margin: float = 0.18,
    min_dollar_profit: float = 8.00,
    min_comp_count: int = 3,
    min_exit_price: float = 35.0,
    max_exit_price: float = 200.0,
    inbound_tax_rate: float = 0.0,
    comp_haircut: float = 0.95,
) -> BidEvaluation:
    """Computes strict Max Bid ceiling from median comp after fees, shipping, and target margin."""
    if comp_count < min_comp_count or median_comp <= 0:
        return BidEvaluation(
            0.0, exit_channel, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
            False, f"Insufficient comps ({comp_count} < {min_comp_count})"
        )

    expected_exit = round(median_comp * comp_haircut, 2)
    if expected_exit < min_exit_price or expected_exit > max_exit_price:
        return BidEvaluation(
            expected_exit, exit_channel, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
            False, f"Exit ${expected_exit:.2f} outside ${min_exit_price:.0f}-${max_exit_price:.0f} box"
        )

    if exit_channel == "psa_vault":
        fee = calc_psa_vault_fee(expected_exit)
        net_payout = round(expected_exit - fee, 2)
    else:
        fee, net_payout = calc_ebay_store_net_payout(expected_exit)

    target_profit = max(round(expected_exit * target_net_margin, 2), min_dollar_profit)
    max_landed_cost = round(net_payout - target_profit, 2)
    max_bid = round((max_landed_cost / (1.0 + inbound_tax_rate)) - inbound_shipping, 2)
    headroom = round(max_bid - current_bid, 2)

    if max_bid <= 5.0:
        return BidEvaluation(
            expected_exit, exit_channel, fee, net_payout, target_profit,
            max_landed_cost, max_bid, headroom, target_profit,
            False, f"Max bid ${max_bid:.2f} below $5 floor"
        )

    if current_bid >= max_bid:
        return BidEvaluation(
            expected_exit, exit_channel, fee, net_payout, target_profit,
            max_landed_cost, max_bid, headroom, target_profit,
            False, f"Bid ${current_bid:.2f} already >= max ${max_bid:.2f}"
        )

    return BidEvaluation(
        expected_exit_price=expected_exit,
        exit_channel=exit_channel,
        selling_fee=fee,
        net_payout=net_payout,
        target_profit=target_profit,
        max_landed_cost=max_landed_cost,
        max_bid=max_bid,
        headroom=headroom,
        projected_profit_at_max_bid=target_profit,
        actionable=True,
    )
