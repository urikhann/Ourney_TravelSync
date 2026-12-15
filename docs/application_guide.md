# Application guide

## Plan a group trip

1. Register, verify your email, and sign in.
2. Create a trip and invite the other members. Trips support up to ten members
   and one to three days.
3. Each member enters ten preference ratings from 1 to 5, personal exclusions,
   and confirmation for every trip date. Optional taste selections provide text
   for recommendation methods that use it.
4. Generate group recommendations in **Places**. Place details include available
   descriptions, reported hours, prices, and map links.
5. The trip owner can select recommendations in **Places** and choose
   **Plan with selected places**. Assign each must-visit stop a date. Dates with
   confirmed closures are disabled and marked **Closed**. The planning form also
   accepts must-visit places from catalogue search.
6. Set daily start and return times and locations. You can reuse the first day's
   settings and override estimated visit durations. Build the itinerary to check
   routes, day bounds, opening windows, member rules, and daily composition.
   A failed rebuild keeps the saved itinerary and its votes.
7. Review the stops, unknown-hours warnings, cost subtotal, and solver status,
   then vote on the saved plan.
8. Open **Your day at a glance → View map** to explore saved visits. Use chat
   for a validated replacement or replanning proposal, review its place details,
   and obtain the separate group approval before applying it.

You can move between tabs within the trip while recommendations, itinerary
generation or a chat request is running. When a task completes on another tab,
the notification links to the result. Failed tasks show the error and a retry
option when available.

Proposal cards identify visits **To be excluded**, **To be included**, or a
**Time adjustment**. Proposal exclusions apply to the proposed schedule.
The saved plan changes after majority approval, and the Original plan remains
available. See [proposal details](proposal_place_details.md).

## How the components work

| Component | Behavior | Reference |
|---|---|---|
| Accounts and trips | Token authentication, membership checks, invitations and versioned preferences | [API routes](../api/app/routes/) |
| Individual scoring | E5 hybrid relevance with labeled feature fallback | [Scoring](e5_hybrid.md) |
| Group recommendations | Per-member candidate union and GFAR aggregation | [Tie handling](tie_policy.md) |
| Itinerary candidates | Day-specific retrieval from the pinned catalogue | [Candidate retrieval](itinerary_candidate_retrieval.md) |
| Planning data | Operating facts and directed Kakao driving routes | [Planning service](../services/planning_data/README.md) |
| Optimization | CP-SAT scheduling followed by independent E3 validation | [Optimizer](optimizer.md) |
| Publication | Fresh-input checks and atomic replacement of saved plans | [API integration](optimizer_app_integration.md) |
| Chat assistant | Read-only tools and validated suggestions, with a rules fallback | [Agent](../services/agent/README.md) |

## Limits

- Availability entry confirms dates within the shared daily window; it does not
  collect each member's hourly schedule.
- Driving is the supported route mode. Missing route data stops planning.
- Known hours and closures are enforced; unknown hours retain warnings.
- Visit durations are estimates unless overridden. The app does not offer
  accessibility assistance. Chat shortcuts can request estimated indoor or lower-walking
  alternatives; they do not obtain a weather forecast.
- Costs show only supplied fees and fares. Hybrid relevance and GFAR gains are
  not measured satisfaction or acceptance probabilities.
- Email delivery requires SMTP configuration. Without it, codes appear in local logs.

See [Docker setup](../DOCKER.md) for service configuration and
[optimizer tests](optimizer_verification.md) for validation commands.
