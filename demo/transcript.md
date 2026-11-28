# Demo transcript: demo

## 00:00  Architecture

This project is a security and FinOps posture that acts, built the way an SRE would build it. Four layers. Prevent: organization policies as code, plus a custom constraint written for this organization that refuses any compute instance without a cost-center label. Detect: Cloud Asset Inventory feeds publish every IAM and resource change to Pub Sub within seconds. Respond: a Cloud Run guardian evaluates each change against a unit-tested rule set, fixes what is safe to fix on its own, alerts a human for the rest, and writes every decision to BigQuery with the detect-to-fix latency, which is the S L I of the control. Optimise: a scheduled scanner prices the waste in the project, a janitor deletes expired sandbox resources, and a budget at one hundred percent stops sandbox machines. Everything is Terraform, and a keyless read-only pipeline verifies the posture every day.

## 01:05  Prevent

Prevention first, because a refused change is a finding that never existed. Three attempts. A service account key: refused, key creation is disabled by policy. A public bucket: the allUsers binding is refused by public access prevention, inherited from the organization. And a virtual machine without a cost-center label: refused by the custom constraint, with the constraint named in the error. The same machine with the label is created. Cost attribution is a precondition, not a cleanup.

## 01:40  Policies

The policies as the console shows them for this project: the built-in constraints and the custom one, all enforced, all declared in Terraform. The custom constraint lives at the organization; the policy that enforces it lives on the project, so another project can opt in with one resource.

## 01:58  Open firewall

Now the detect and respond loop. I create a firewall rule that allows S S H from the whole internet. The asset feed sees the new rule, the guardian classifies it as an open firewall on an admin port, and disables it. The drill measures the wall clock from the create call until the rule reads disabled; the finding in BigQuery records the latency from the change itself. The rule is disabled, not deleted, so whoever created it can see what happened.

## 02:27  Rogue grant

Second drill: someone grants editor on the project to an outside Google account. The IAM policy feed publishes the new binding, the guardian recognises a sensitive role granted to a principal outside the allow list, and writes the policy back without that member. The project's own service accounts and the owner are allow-listed; a foreign service account would only raise an alert, because that might be a legitimate deployment identity, and that distinction is written in the rules, not left to whoever is on call.

## 03:00  Ledger

Every decision lands in one ledger: the rule, the severity, the asset, what was done, and the seconds from change to fix. The guardian also logs every event it evaluates, including the ones that produced no finding, so a quiet log means the loop is alive, not that it is broken. The same findings drive custom metrics and a critical alert.

## 03:23  Waste and janitor

FinOps with the same discipline. I plant typical waste: an unattached disk, a reserved external I P nobody uses, a stopped machine that still pays for its disk, and a running machine without an owner label. The scan prices each item in dollars per month and writes a ledger of its own. Then the same job runs as the janitor: it deletes only resources labelled sandbox whose time-to-live label has passed, and reports everything else. Deleting on heuristics is how cost tooling loses trust; deleting on an explicit contract is boring, which is the point.

## 03:58  Budget

A budget on the project publishes to Pub Sub at fifty, ninety and one hundred percent, and on forecast. Billing notifies on its own schedule, so the drill publishes a message in exactly Cloud Billing's format, flagged as simulated, at one hundred and two percent. The guardian stops every running sandbox machine, and the finding says it was a simulation. The response path is the real one.

## 04:23  Dashboard and CI

The dashboard: violations by rule and action, detect-to-fix seconds, estimated waste by category, resources flagged. Two alerts: any critical finding, and waste above twenty dollars a month. And the pipeline: on every push and every morning, GitHub Actions unit-tests the rules and then, keylessly and read-only, verifies the live posture: policies effective, feeds present, guardian answering. If the posture drifts, the build fails.

## 04:56  Wrap-up

Everything shown is in the repository: the policies and the custom constraint, the feeds, the guardian with its rules and tests, the scanner and janitor, the budget wiring, the ledger, metrics, alerts and dashboard, the drills with their measured seconds, and the teardown that removes it all, including the constraint from the organization. Idle, this costs about nothing. Thanks for watching.
