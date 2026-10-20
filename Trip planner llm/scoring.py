
def calculate_budget_score(user_budget, entry_cost):
    """
    Return 1 if entry cost is within 10% of the total budget.
    Otherwise, return 0.
    Reject invalid budget and entry-cost values.
    """
    if user_budget <= 0:
        raise ValueError("User budget must be greater than zero.")

    if entry_cost < 0:
        raise ValueError("Entry cost cannot be negative.")

    budget_limit = user_budget * 0.10

    if entry_cost <= budget_limit:
        return 1

    return 0
