# Remaining scope and useful next improvements

The package maps 44 organizing families to scoped code/services, but is not a complete plant engineering suite. Remaining work should be driven by its effect on a decision and by independently available validation data.

## High impact on economic/environmental conclusions

1. **Source-qualified project data:** vendor equipment quotes/capacity ranges, regional/date-specific utilities, actual feed/product quality and price, waste disposition, upstream activity/factor data. Software polish cannot replace these inputs.
2. **Utility supply and heat quality:** temperature-grade-compatible recovered heat, boiler/heat-pump supply, auxiliary loads and source capacity. A minimum-utility target must not be subtracted blindly from native duties. Supply transitions should report incremental cost/emissions without double counting.
3. **Cooling-water systems:** coupled evaporation/drift/blowdown/chemistry and fan/pump power rather than a single assumed makeup fraction; link treatment and withdrawal/consumption boundaries explicitly.
4. **Detailed project lifetime:** construction schedule, ramp-up, degradation, replacements, shutdown/decommissioning, inflation/real-vs-nominal basis and explicit time-varying factors. Existing financial methods support annual arrays and specified assumptions but are not a full project-finance model.
5. **Physical operating uncertainty:** uncertain operating points require native physical re-solves and convergence/balance records. Current correlated price/factor uncertainty is fixed-process and cannot claim this capability.
6. **Full environmental inventory:** credible upstream/downstream data, region/time/method-qualified characterization, treatment byproducts/sludge and consistent allocation. Current inventory and characterization routines do not make an ISO-reviewed LCA or permit model.

These are priorities, not statements that the proposed modules have already been implemented. In particular, cooling-tower balance and utility-transition calculations were discussed before the API-only change but were not delivered as additional calculators in the 67-method release.

## Detailed physical design

- Heat-exchanger network synthesis, grade-constrained utilities, area/cost optimization, exchanger geometry, pressure-drop coupling and phase-change rating beyond the current bounded models.
- Stiff multireaction/catalyst/nonconstant-density kinetics with validated property/transport data and rigorous runaway analysis.
- Compressor real-gas/property packages and two-phase/compressible hydraulics.
- Vessel external pressure, fatigue/buckling, supports, nozzles, full current code requirements and certification.
- Experimentally qualified competitive adsorption/breakthrough, membrane fouling, regeneration, crystallization kinetics/particle-size distribution and separation internals.
- Vendor pump curves/NPSHr across operating ranges, actual fluid properties and coupled system constraints.
- Reaction/two-phase relief, certified capacities, dispersion/ecotoxicology/permit studies, and full independent hazard review.

## Software/deployment

Expand installed-package compatibility evidence across Python/OS versions; the recorded native-engine platform remains separate. Add sustained load/long-running recovery tests if remote service deployment is planned. Authentication, authorization, rate limits, TLS/reverse proxy and managed DB migrations are not implemented in the localhost server. Continuous optimizers and global-optimum proofs are separate from bounded grid exploration. Keep UI out unless a new product requirement explicitly reintroduces it.
