# docs/

`plan.md` is the design document shared with the team: goal, architecture, scenarios, Data Quality and model, SOVA contract, sandbox limits, timeline and acceptance criteria.

- When a design decision changes, update `plan.md` in the same change and record the date and the reason (there are examples already: Terraform, Glue 5.1, DQ rules, S4 adjustment).
- The "Integration contract with SOVA" section is the reference for the other team.

`demo_script.md` is the presentation script (blocks, what to show in the console, what to say, questions and plan B). If resource names, commands or scenario results change, update it too.

`demo_runs.md` lists the run IDs, Data Quality result IDs and incident files of the scenario set already run, with console links.

`live_run.md` is the step by step for running the combined scenario S9 by hand in each session, with the Athena queries to show while it runs.

`platform_dataset_analysis.md` analyzes the platform metrics dataset (`airline_ds`), not used by the POC yet.
