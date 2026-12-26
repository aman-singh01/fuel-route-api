import time
from urllib.parse import urlencode

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

from .errors import PlannerError
from .services import plan_trip


def _plan_from(request):
    start = request.GET.get("start", "").strip()
    finish = request.GET.get("finish", "").strip()
    if not start or not finish:
        raise PlannerError("Both 'start' and 'finish' are required.")
    if max(len(start), len(finish)) > 200:
        raise PlannerError("Locations may be at most 200 characters.")
    try:
        min_saving = float(request.GET.get("min_saving", settings.MIN_STOP_SAVING_USD))
    except ValueError:
        min_saving = -1
    if not 0 <= min_saving <= 1000:
        raise PlannerError("'min_saving' must be a number of dollars from 0 to 1000.")
    return plan_trip(start, finish, min_saving)


@require_GET
def route_api(request):
    began = time.perf_counter()
    try:
        plan, calls = _plan_from(request)
    except PlannerError as exc:
        return JsonResponse({"error": str(exc)}, status=exc.status)
    query = urlencode({
        k: request.GET[k] for k in ("start", "finish", "min_saving") if k in request.GET
    })
    route = plan.pop("route")
    return JsonResponse({
        **plan,
        "map_url": request.build_absolute_uri(f"{reverse('route-map')}?{query}"),
        "meta": {
            "external_api_calls": calls,
            "response_ms": round((time.perf_counter() - began) * 1000),
        },
        "route": route,
    })


@require_GET
def route_map(request):
    """The same plan drawn on a map; it comes from the cache after an API call."""
    try:
        plan, _ = _plan_from(request)
    except PlannerError as exc:
        return render(request, "planner/map.html", {"error": str(exc)}, status=exc.status)
    return render(request, "planner/map.html", {"plan": plan})
