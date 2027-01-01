# API changelog

Dated notes on changes to what the public JSON routes answer. Newest first.

## 2027-01-01

- `GET /verdict/{server_id}/detail`: `risk_tier` is the published overall rating, the one the server's public page
  shows. `verdict` and `derived.published_overall_risk` are the same value. Before this date `risk_tier` read CRITICAL
  whenever the data sensitivity axis (or another axis) read CRITICAL, so API users will see lower values on those
  listings; no page changes. The axis information is kept in `derived.any_axis_critical` and `derived.critical_axes`.
  A listing whose rating rests on a public report, a version floor or a Critical decision still answers CRITICAL.
- `GET /export/{id}`, `/servers/{id}/risk_axes`, `/axis-scores/summary/{id}`, `/servers/{id}/axis-scores-summary`:
  `overall_risk` is the published overall rating. The model's own label is in `model_overall_risk` (last column in the
  CSV). Where a public record sets the rating of a listing that has no score of ours, or whose model labels are held
  back, the overall row carries that rating and no figures. A second listing of a server answers with its main listing; `requested_server_id` carries the id asked for.
