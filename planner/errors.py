class PlannerError(Exception):
    """A problem to report to the caller, with the HTTP status to use."""

    status = 400


class NoFeasiblePlan(PlannerError):
    status = 422


class UpstreamError(PlannerError):
    status = 502
