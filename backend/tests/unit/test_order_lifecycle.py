from app.core.order_lifecycle import OrderStatus, can_cancel, is_finished, next_status


def test_stages_run_in_the_required_order():
    stages = [OrderStatus.PLACED]
    while following := next_status(stages[-1]):
        stages.append(following)
    assert stages == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


def test_cancel_only_before_preparing():
    assert [s for s in OrderStatus if can_cancel(s)] == ["PLACED", "ACCEPTED"]


def test_finished_orders():
    assert [s for s in OrderStatus if is_finished(s)] == ["DELIVERED", "CANCELLED"]
