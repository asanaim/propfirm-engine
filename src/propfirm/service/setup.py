"""The engine setup, and policy changes as journaled inputs.

A new journal starts from the policy file: its trading settings and every
rule set it lists (`setup_from_policy`). After that the setup is fixed, and
the engine service turns later edits of the file into inputs at start-up
(`policy_changes`):

- a rule-set version not yet known → AddRuleSet;
- a known version whose numbers differ → refused: versions never change, so
  the file must raise that stage's `version`;
- trading settings that differ from those in force → UpdateTrading, which
  needs a new `trading.config_version`; one that changes trading conditions
  is held until its published notice is due (rule AC03).

Prices in development are synthetic only (CLAUDE.md).
"""

from collections.abc import Mapping
from dataclasses import replace

from propfirm.journal.conditions import conditions_digest
from propfirm.journal.inputs import AddRuleSet, Input, UpdateTrading
from propfirm.journal.machine import Machine
from propfirm.journal.setup import EngineSetup, installed_tzdata
from propfirm.policy import DEFAULT_POLICY, Policy, PolicyError, load_policy
from propfirm.trading.instruments import InstrumentSpec


def setup_from_policy(policy: Policy) -> EngineSetup:
    return EngineSetup(
        config_version=policy.trading.config_version,
        instruments=policy.trading.instruments,
        rule_sets=policy.published_rule_sets(),
        guard=policy.trading.guard,
        news_windows=(),
        trade_blocks=(),
        tzdata_version=installed_tzdata(),
    )


def development_setup() -> EngineSetup:
    """The setup of a new journal under the shipped policy file."""
    return setup_from_policy(load_policy(DEFAULT_POLICY))


def changes_conditions(old: InstrumentSpec, new: InstrumentSpec) -> bool:
    """Whether traders are due notice of this change: anything but swap
    rates (they follow the central banks) and holiday closures (they follow
    the exchanges' calendars)."""
    hours = new.hours
    if hours is not None and old.hours is not None:
        hours = replace(hours, closures=old.hours.closures)
    return replace(new, swap=old.swap, hours=hours) != old


def held_for_notice(
    policy: Policy, machine: Machine, ts: int, announced: Mapping[str, tuple[int, str]]
) -> bool:
    """Whether the policy's trading settings wait for a notice: `announced`
    maps a config version to the time it may take effect."""
    if not policy.trading.notice_days:
        return False
    in_force = machine.supervisor.engine.instruments
    if not any(
        spec.name in in_force and changes_conditions(in_force[spec.name], spec)
        for spec in policy.trading.instruments
    ):
        return False
    notice = announced.get(policy.trading.config_version)
    if notice is None:
        return True
    due, conditions = notice
    return ts < due or conditions != conditions_digest(policy.trading.instruments)


def policy_changes(
    policy: Policy,
    machine: Machine,
    ts: int,
    announced: Mapping[str, tuple[int, str]] | None = None,
) -> list[Input]:
    """The inputs that bring the engine in line with `policy`; raise
    PolicyError for a change that needs a new version number first. With
    `announced`, trading settings still due a notice are left out."""
    changes: list[Input] = []
    known = machine.rule_sets
    for rule_set in policy.published_rule_sets():
        current = known.get(rule_set.rsv_id)
        if current is None:
            changes.append(AddRuleSet(rule_set, ts))
        elif current != rule_set:
            raise PolicyError(
                f"rule set {rule_set.rsv_id} is already published with other numbers: "
                f"raise the stage's version in the policy file"
            )
    engine = machine.supervisor.engine
    trading = policy.trading
    in_force = engine.instruments
    changed = tuple(spec for spec in trading.instruments if in_force.get(spec.name) != spec)
    guard_changed = trading.guard != engine.guard_config
    if changed or guard_changed or trading.config_version != engine.config_version:
        if trading.config_version == engine.config_version:
            raise PolicyError(
                "trading settings changed: set a new trading.config_version in the policy file"
            )
        guard = trading.guard if guard_changed else None
        if announced is None or not held_for_notice(policy, machine, ts, announced):
            changes.append(UpdateTrading(trading.config_version, changed, guard, ts))
    return changes
