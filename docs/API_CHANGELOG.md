# API changelog

Dated notes on changes to what the public JSON routes answer. Newest first.

## 2027-01-01

- `GET /api/alternatives/{server_id}`: a server that is listed under several directories is offered once, not once per
  listing. The listing shown is the server's main one when it has a tool list, otherwise the listing with the most
  matching tools; `matching_tool_count` is that listing's count.
- `GET /api/action-safety/{server_id}`: `handshake.sign_in_required` is `false` only when the server gave its tool list
  without sign-in, and `"UNKNOWN"` when the tool list was not asked for or nothing was established. Without `read_date`
  the answer joins the newest detailed read with the newest names-only read; each tool carries `read_date` and
  `in_latest_read`. `tool_count` counts the tools the newest read lists, `not_in_latest_read_count` the others.
- `GET /verdict/{server_id}/detail`: `risk_tier` is the published overall rating, the one the server's public page
  shows. `verdict` and `derived.published_overall_risk` are the same value. Before this date `risk_tier` read CRITICAL
  whenever the data sensitivity axis (or another axis) read CRITICAL, so API users will see lower values on those
  listings; no page changes. The axis information is kept in `derived.any_axis_critical` and `derived.critical_axes`.
  A listing whose rating rests on a public report, a version floor or a Critical decision still answers CRITICAL.
- `GET /export/{id}`, `/servers/{id}/risk_axes`, `/axis-scores/summary/{id}`, `/servers/{id}/axis-scores-summary`:
  `overall_risk` is the published overall rating. The model's own label is in `model_overall_risk` (last column in the
  CSV). Where a public record sets the rating of a listing that has no score of ours, or whose model labels are held
  back, the overall row carries that rating and no figures. A second listing of a server answers with its main listing; `requested_server_id` carries the id asked for.
