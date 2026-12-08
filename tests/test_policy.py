from app.policy import minimum_approval_level, stricter, can_approve


def test_small_order_needs_manager():
    assert minimum_approval_level(150_000, 0.90) == "manager"

def test_boundary_250k_is_still_manager():
    assert minimum_approval_level(250_000, 0.90) == "manager"

def test_mid_order_needs_finance_manager():
    assert minimum_approval_level(887_800, 0.90) == "finance_manager"

def test_large_order_needs_director():
    assert minimum_approval_level(1_453_600, 0.90) == "director"

def test_unreliable_supplier_raises_small_order():
    assert minimum_approval_level(150_000, 0.75) == "finance_manager"

def test_unreliable_supplier_never_lowers_director():
    assert minimum_approval_level(2_000_000, 0.75) == "director"

def test_stricter_picks_higher_level():
    assert stricter("manager", "director") == "director"

def test_authority_check():
    assert can_approve("director", "finance_manager")
    assert not can_approve("manager", "finance_manager")