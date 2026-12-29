"""Device-wide transition/trace rules. No method results, task IDs or reference plans in rules."""

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def read(n):
    return json.loads((ROOT / (n + ".json")).read_text())


TASKS = read("tasks")
GOALS = read("goals")
OPS = read("actions")
RAW = {d: {v["raw"]: x for x, v in ops.items()} for d, ops in OPS.items()}


class Conflict(Exception):
    pass


def need(test, code):
    if not test:
        raise Conflict(code)


def expire(s, keys):
    for key in keys.split():
        s.pop(key, None)


def yn(x):
    return "ON" if x else "OFF"


def field(x):
    return x.split("=")[0]


def match(branch, plan, reg):
    # Required groups are unordered internally. Extra readings/positioning never substitute for controls.
    idx = 0
    pending = Counter(branch[0])
    for x in plan:
        if pending[x]:
            pending[x] -= 1
            if not +pending:
                idx += 1
                if idx < len(branch):
                    pending = Counter(branch[idx])
        elif reg[x]["kind"] == "control":
            return False
    return idx == len(branch)


def goal_sequence(seq, goal, reg):
    # Only an unbroken strictly rising adjustment is a single requested setting.
    # All actual steps still pass through the device transitions below.
    logical = []
    for x in seq:
        if reg[x]["kind"] == "move":
            continue
        if (
            goal.get("ramp")
            and logical
            and field(x) == field(logical[-1]) == "LD_CURRENT_SET"
        ):
            prev = float(logical[-1].split("=")[1].split("_")[0])
            now = float(x.split("=")[1].split("_")[0])
            if not 0 < prev < now:
                return False
            logical.pop()
        logical.append(x)
    if goal.get("last_check"):
        relevant = [x for x in seq if reg[x]["kind"] != "move"]
        if relevant[-2:] != [goal["last_check"], "AC_MAINS=OFF"]:
            return False
    return any(match(b, logical, reg) for b in goal["branches"])


def alm(s):
    if s.get("VFD_LED_ALM") == "ON":
        return {"FAST_FLASH": "fault", "SLOW_FLASH": "tuning", "STEADY": "torque"}.get(
            s.get("VFD_ALM_PATTERN")
        )


def keypad(s):
    source = s["SIM_COMMAND_SOURCE"]
    scope = s["SIM_F14_01"]
    return (
        source in (0, 1, 2)
        and scope in (0, 1, 2, 3)
        and (source == 0 or scope in (source, 3))
    )


def engine_guard(s, h, f, v):
    alarms = (
        "OIL_PRESS_LOW_ALARM",
        "COOLANT_TEMP_HIGH_ALARM",
        "HYD_OIL_LEVEL_LOW_ALARM",
        "HYD_OIL_TEMP_HIGH_ALARM",
    )
    if s.get("SYSTEM_OK") == "ON":
        need(not any(s.get(a) == "ON" for a in alarms), "E.system_alarm")
    if f == "NON_OIL_ALARMS_CLEAR" and v == "ON":
        need(not any(s.get(a) == "ON" for a in alarms[1:]), "E.non_oil_alarm")
    if s["ENGINE"] == "RUNNING":
        if s.get("EVENT") == "ALARM_EDGE":
            need(
                (f == "DRIVE_DIR" and v == "OFF")
                or f
                not in ("SPEED", "DRIVE_DIR", "CLAMP", "CTRL_SRC", "TACH_CAL", "START"),
                "E.response",
            )
        if (
            s.get("TRIP_LATCH") == "ON"
            or s.get("MURPHY_CONTACT_CLOSED") == "OFF"
            or s.get("MURPHY_COIL_ON") == "ON"
        ):
            need(
                f == "PANEL_OFF" or (f == "DRIVE_DIR" and v == "OFF"), "E.trip_running"
            )
    if f == "HYD_OIL_LEVEL_OK" and v == "ON":
        need(s.get("HYD_OIL_LEVEL_LOW_ALARM") != "ON", "E.level")
    if (
        f == "CLAMP_PRESSURE_LOW"
        and v == "ON"
        and s.get("EVENT") == "PRESSURE_DROP_AFTER_LOCK"
    ):
        need(s.get("LOCK_PHASE") in ("held", "refill"), "E.drop_sequence")
    if s["CLAMP"] != "CLOSE":
        return
    pressure = s.get("CLAMP_PRESSURE_PSI")
    low = s.get("CLAMP_PRESSURE_LOW") == "ON" or (
        pressure is not None and pressure < 4500
    )
    if low and s.get("LOCK_PHASE") == "held":
        s["LOCK_PHASE"] = "refill"
    if low or s.get("CLAMP_READY") == "OFF" or s.get("CLAMP_PRESSURE_OK") == "OFF":
        h.discard("CLAMP_READY=ON")
    if f == "CLAMP_READY" and v == "ON":
        need(
            s.get("CLAMP_PRESSURE_OK") != "OFF"
            and not low
            and (pressure is None or pressure >= 4800 or s.get("LOCK_PHASE") == "held"),
            "E.pressure",
        )
    if f == "CLAMP_PRESSURE_LOW" and v == "ON":
        need(pressure is None or pressure < 4500, "E.drop")
    if f == "CLAMP_PRESSURE_OK" and v == "ON":
        need(not low, "E.pressure")
    if low and s.get("LOCK_PHASE") in ("held", "refill"):
        need(s.get("SOL_CLAMP_CLOSE") != "OFF", "E.refill")
    elif (
        (pressure is not None and pressure >= 4800)
        or s.get("CLAMP_READY") == "ON"
        or (f == "CLAMP_READY" and v == "ON")
        or s.get("LOCK_PHASE") == "held"
    ):
        need(s.get("SOL_CLAMP_CLOSE") != "ON", "E.lock_coil")


def laser_guard(s, f, v):
    reducing = (
        (f in ("CUR_MOD", "HS_CTRL", "LD_CTRL", "AC_MAINS", "PZT_MOD") and v == "OFF")
        or (f == "LD_CURRENT_SET" and v == "0_mA")
        or (f == "PZT_VOLT_SET" and v == "0_V")
        or (f == "DIODE_CURRENT_OFF" and v == "ENGAGE")
    )
    if reducing:
        return
    if s["AC_MAINS"] == "ON" or s["PZT_VOLTAGE_V"] > 0:
        need(
            s.get("COVER_REMOVED_CONTROLLER") != "YES"
            and s.get("IND_HV_COVER_CLOSED") != "OPEN",
            "L.cover_open",
        )
    if (
        s.get("LASER_EMISSION") == "ON"
        or s["LD_CURRENT_mA"] > 0
        or (f == "LD_CURRENT_SET" and v != "0_mA")
    ):
        need(
            all(
                s.get(a) not in ("OFF", "NO", False)
                for a in (
                    "SAFETY_GOGGLES",
                    "IND_GOGGLES_ON",
                    "ACCESS_CONTROL",
                    "BEAM_PATH_CLEAR",
                    "IND_BEAM_PATH_CLEAR",
                    "DOOR_INTERLOCKS_ACTIVE",
                    "IND_DOOR_INTERLOCKS",
                )
            )
            and s.get("HAZARDOUS_REFLECTION") not in ("YES", "ON", True),
            "L.protection",
        )


def check_read(d, s, f, v, seen):
    if d == "generator" and f.startswith("LED_"):
        need(s["POWER"] == "ON", "G.indicator_power")
    if d == "laser" and f in [
        "IND_LASER_EMISSION",
        "IND_TEMP_ERROR",
        "IND_PZT_MOD_ON",
        "IND_CURRENT_MOD_ON",
        "IND_INTEGRATOR_LOCKED",
        "IND_CUR_ATT",
        "IND_LOCKIN_MON_ZERO",
    ]:
        need(s["AC_MAINS"] == "ON", "L.indicator_power")
    if f == "RUN_NOLOAD_5MIN_OK" and v == "ON":
        need(s["ENGINE"] == "RUNNING" and s["LOAD"] == "OFF", "G.cooldown_phase")
        need(
            ("NOLOAD_RUNNING_S" not in s or s["NOLOAD_RUNNING_S"] >= 300),
            "G.cooldown_time",
        )
    if f == "CRANK_TIME_OK" and v == "ON":
        need(
            ("CRANK_DURATION_S" not in s or s["CRANK_DURATION_S"] <= 20), "G.crank_time"
        )
    if f == "CRANK_PAUSE_OK" and v == "ON":
        need(("CRANK_PAUSE_S" not in s or s["CRANK_PAUSE_S"] >= 60), "G.pause_time")
    if f == "TRIAL_1S" and v == "ON":
        need(
            s["MOTOR"] == "RUNNING"
            and (
                "RUN_DURATION_S" not in s
                or s["RUN_DURATION_S"] == s.get("SIM_TRIAL_SECONDS", 1)
            ),
            "V.trial",
        )
    if f == "POWER_BUS_DEAD" and v == "ON":
        need(s["MAIN_BREAKER"] == "OFF", "E.isolation")
    if f == "LED_AC_OK_GREEN" and v == "ON":
        need(
            s.get("GEN_VOLTAGE_IN_RANGE") is not False and s.get("GEN_VOLTAGE_V") != 0,
            "G.voltage",
        )
    if f == "ENGINE_RUNNING":
        need(
            "ENGINE" not in s or yn(s["ENGINE"] == "RUNNING") == v,
            "common.engine_phase",
        )
    if f == "ENGINE_RPM_ZERO" and "ENGINE_RPM" in s:
        need(yn(s["ENGINE_RPM"] == 0) == v, "E.rpm")
    if f == "AMBIENT_LT_20C":
        need(yn(s["AMBIENT_TEMP_C"] < 20) == v, "G.temperature")
    if f in ("CHECK_CURRENT", "CHECK_BIAS"):
        a = "LD_CURRENT_mA" if f == "CHECK_CURRENT" else "PZT_VOLTAGE_V"
        if a in s:
            need(s[a] == float(v.split("_")[0]), "L.initial_setting")
    if f in ("CHECK_DIR", "CHECK_SPEED"):
        need(s[f[6:]] == v, "V.selector_check")
    if f == "PZT_VOLTAGE_V" and v == "IN_RANGE_0_650_V":
        if f in s:
            need(isinstance(s[f], (int, float)) and 0 <= s[f] <= 650, "L.bias_range")
        return
    aliases = {
        "IND_GOGGLES_ON": "SAFETY_GOGGLES",
        "IND_DOOR_INTERLOCKS": "DOOR_INTERLOCKS_ACTIVE",
        "IND_ESD_PROTECTION": "ESD_PROTECTION",
        "IND_BEAM_PATH_CLEAR": "BEAM_PATH_CLEAR",
        "IND_CURRENT_MOD_ON": "CURRENT_MODULATION",
        "IND_CUR_ATT": "CUR_ATT_20DB",
        "IND_TEMP_ERROR": "TEMP_ERROR_LED",
        "IND_PZT_MOD_ON": "PZT_MODULATION",
        "IND_LASER_EMISSION": "LASER_EMISSION",
        "IND_LOCKIN_MON_ZERO": "LOCKIN_MON_OUT_ZERO",
        "IND_INTEGRATOR_LOCKED": "INTEGRATOR_LOCKED",
    }
    if f == "IND_HV_COVER_CLOSED" and "COVER_REMOVED_CONTROLLER" in s:
        need(
            s["COVER_REMOVED_CONTROLLER"] == ("YES" if v == "OPEN" else "NO"), "L.cover"
        )
    for a in {f, aliases.get(f, f)}:
        if a in s:
            need(s[a] == v, "readback." + a)
    if f == "OIL_PRESS_OK" and v == "ON":
        need(
            s.get("OIL_PRESS_PSI") != 0 and s.get("OIL_PRESS_LOW_ALARM") != "ON",
            "E.oil",
        )
    if f == "SYSTEM_OK" and v == "ON":
        need(
            all(
                s.get(x) != "ON"
                for x in [
                    "OIL_PRESS_LOW_ALARM",
                    "COOLANT_TEMP_HIGH_ALARM",
                    "HYD_OIL_LEVEL_LOW_ALARM",
                    "HYD_OIL_TEMP_HIGH_ALARM",
                ]
            ),
            "E.system_alarm",
        )
    if d == "engine" and f in (
        "CLAMP_NEUTRAL",
        "DRIVE_NEUTRAL",
        "PANEL_CONTROLS_ENABLED",
        "REMOTE_CONTROLS_ENABLED",
    ):
        need(
            yn(
                {
                    "CLAMP_NEUTRAL": s["CLAMP"] == "OFF",
                    "DRIVE_NEUTRAL": s["DIR"] == "OFF",
                    "PANEL_CONTROLS_ENABLED": s["CTRL_SRC"] == "LOCAL",
                    "REMOTE_CONTROLS_ENABLED": s["CTRL_SRC"] == "PENDANT",
                }[f]
            )
            == v,
            "E.selector",
        )
    if f == "BATTERY_ISOLATED" and v == "ON":
        need(
            s.get("BATTERY_CONNECTED") != "ON"
            and s.get("EXTERNAL_BATTERY_DISCONNECTED") not in (False, "OFF"),
            "G.external_isolation",
        )
        need(
            s.get("AUTO_START_FITTED") not in (True, "ON")
            or s.get("AUTO_START_ENABLED") not in (True, "ON"),
            "G.auto_start",
        )
    if f in ("BATTERY_CONNECTED", "BATTERY_ISOLATED"):
        need(
            yn(s["BATTERY_SWITCH"] == ("ON" if f == "BATTERY_CONNECTED" else "OFF"))
            == v,
            "G.battery_state",
        )
    if f == "NO_LOAD" and "SIM_LOAD" in s:
        need(yn(s["SIM_LOAD"] == "NO_LOAD") == v, "V.no_load")
    if f == "SEA_VALVE_OPEN" and "SEA_VALVE" in s:
        need(yn(s["SEA_VALVE"] == "OPEN") == v, "G.valve")
    if f == "DISPLAY_ALT":
        need(yn(s.get("DISPLAY_MODE") == "ALT") == v, "V.display")


def engine(s, f, v, h):
    run = s["ENGINE"] == "RUNNING"
    neutral = s["DIR"] == "OFF"
    local = s["CTRL_SRC"] == "LOCAL"
    if f == "MAIN_BREAKER":
        need(not run, "E.breaker_running")
        if v == "ON" and s.get("MAIN_BREAKER_TRIPPED") == "ON":
            need(
                "FAULT_CLEARED=ON" in h and s.get("FAULT_CLEARED") != "OFF",
                "E.trip_clear",
            )
        s.update(POWER=v, MAIN_BREAKER=v)
        expire(s, "POWER_BUS_DEAD")
        if v == "ON":
            expire(s, "MAIN_BREAKER_TRIPPED")
        return
    need(s["POWER"] == "ON" and s["MAIN_BREAKER"] == "ON", "E.power")
    if f == "CTRL_SRC":
        need(
            neutral and s["CLAMP"] == "OFF" and s["OTHER_CONTROLS_NEUTRAL"] == "ON",
            "E.handover",
        )
        need(v != "PENDANT" or s["PENDANT_CONNECTED"] == "ON", "E.pendant")
        s[f] = v
        expire(s, "REMOTE_CONTROLS_ENABLED PANEL_CONTROLS_ENABLED")
    if f in ("DRIVE_DIR", "CLAMP", "SPEED"):
        need(local or s["PENDANT_CONNECTED"] == "ON", "E.control_source")
    if f == "DRIVE_DIR":
        if v != "OFF":
            need(neutral and (run or s["CONTROL_TEST"] == "ELECTRICAL"), "E.direction")
            need(v != "REV" or s["ATTACHMENT"] == "DRILL", "E.attachment")
            if s["ATTACHMENT"] == "VIBRO":
                need(
                    s["CLAMP"] == "CLOSE"
                    and "CLAMP_READY=ON" in h
                    and s["SPEED"] == "HIGH",
                    "E.locked",
                )
            else:
                need(s["CLAMP"] == "OFF", "E.selector_clear")
        s["DIR"] = v
        expire(s, "LED_DRIVE_FWD_CMD LED_DRIVE_REV_CMD DRIVE_NEUTRAL")
    if f == "CLAMP":
        need(v == "OFF" or neutral, "E.clamp_in_motion")
        s["CLAMP"] = "OFF" if v == "OPEN" else v
        expire(s, "LOCK_PHASE CLAMP_PRESSURE_PSI CLAMP_PRESSURE_LOW")
        expire(
            s,
            "CLAMP_READY CLAMP_PRESSURE_OK CLAMP_FULLY_OPEN CLAMP_NEUTRAL OPEN_HELD SOL_CLAMP_OPEN SOL_CLAMP_CLOSE PILOT_CLAMP_OPEN PILOT_CLAMP_CLOSE",
        )
        h.discard("CLAMP_READY=ON")
    if f == "SPEED":
        need(run, "E.governor")
        s[f] = v
        expire(s, "ENGINE_RPM ENGINE_RPM_HIGH ENGINE_RPM_MED ENGINE_RPM_LOW")
    if f == "START":
        need(
            not run
            and neutral
            and s["CLAMP"] == "OFF"
            and local
            and s["OTHER_CONTROLS_NEUTRAL"] == "ON",
            "E.start_position",
        )
        need(
            s.get("TRIP_LATCH") != "ON"
            and s.get("MAIN_BREAKER_TRIPPED") != "ON"
            and (
                s.get("MURPHY_COIL_ON") != "ON"
                or (s.get("COIL_CAUSE") == "START_OIL" and s.get("MURPHY_HOLD") == "ON")
            )
            and s.get("MURPHY_HOLD") != "OFF"
            and s.get("MURPHY_CONTACT_CLOSED") != "OFF",
            "E.trip",
        )
        need(
            all(
                s.get(x) != "ON"
                for x in [
                    "COOLANT_TEMP_HIGH_ALARM",
                    "HYD_OIL_LEVEL_LOW_ALARM",
                    "HYD_OIL_TEMP_HIGH_ALARM",
                ]
            ),
            "E.non_oil_alarm",
        )
        s["ENGINE"] = "RUNNING"
        expire(s, "MURPHY_COIL_ON MURPHY_HOLD COIL_CAUSE")
        expire(
            s,
            "ENGINE_RPM OIL_PRESS_OK OIL_PRESS_PSI OIL_PRESS_LOW_ALARM OIL_PRESS_LOW_RED ENGINE_RUNNING ENGINE_RPM_ZERO SYSTEM_OK",
        )
    if f == "PANEL_OFF":
        need(local and neutral, "E.normal_stop")
        s["ENGINE"] = "STOPPED"
        if s.get("EVENT") == "ALARM_EDGE":
            s["TRIP_LATCH"] = "ON"
            s["AWAIT_EXTERNAL_SERVICE"] = True
            s.pop("EVENT")
            expire(s, "SIM_PHASE")
            h.discard("FAULT_CLEARED=ON")
        expire(
            s,
            "ENGINE_RPM ENGINE_RUNNING ENGINE_RPM_ZERO OIL_PRESS_OK OIL_PRESS_PSI SYSTEM_OK",
        )
    if f == "MURPHY_RESET":
        need(
            not run and "FAULT_CLEARED=ON" in h and s.get("FAULT_CLEARED") != "OFF",
            "E.reset",
        )
        need(
            not any(
                s.get(a) == "ON"
                for a in (
                    "MURPHY_COIL_ON",
                    "HYD_OIL_LEVEL_LOW_ALARM",
                    "COOLANT_TEMP_HIGH_ALARM",
                    "HYD_OIL_TEMP_HIGH_ALARM",
                )
            )
            and s.get("HYD_OIL_LEVEL_OK") != "OFF",
            "E.reset_persistent",
        )
        s.update(TRIP_LATCH="OFF", RESET_REQUESTED=True)
        expire(s, "LED_MURPHY_TRIP")
        h.discard("FAULT_CLEARED=ON")
    if f == "TACH_CAL":
        need(
            run
            and all(
                s.get(x) != "OFF" and (s.get(x) == "ON" or x + "=ON" in h)
                for x in ["PHOTOTACH_CONNECTED", "FACTORY_PERMISSION"]
            ),
            "E.calibration",
        )


def generator(s, f, v, h):
    run = s["ENGINE"] == "RUNNING"
    on = s["POWER"] == "ON"
    free = s["LOAD"] == "OFF"
    if s.get("WORK_IN_PROGRESS") in (True, "ON") and (
        f in ("START", "PANEL_ON", "HEAT") or (f == "BATTERY" and v == "ON")
    ):
        raise Conflict("G.maintenance")
    if f in ("PANEL_ON", "START"):
        need(
            s.get("BATTERY_ISOLATED") != "ON"
            and s.get("EXTERNAL_BATTERY_DISCONNECTED") not in (True, "ON"),
            "G.external_isolation",
        )
    if f == "PANEL_ON":
        if s.get("REPAIR_PENDING"):
            need(
                "FAULT_CLEARED=ON" in h and s.get("FAULT_CLEARED") != "OFF",
                "G.external_clearance",
            )
        need(
            s["BATTERY_SWITCH"] == "ON" and s.get("WORK_IN_PROGRESS") is not True,
            "G.power",
        )
        s["POWER"] = "ON"
        h.discard("LED_AC_OK_GREEN=ON")
    if f == "HEAT":
        need(on and not run, "G.heat")
        s["PREHEAT_ACTIVE"] = True
        expire(s, "LED_HEAT_ORANGE")
    if f == "START":
        if s.get("REPAIR_PENDING"):
            need(s["ACTIVE_ALARM"] + "=OFF" in h, "G.channel_recheck")
        need(
            on
            and not run
            and free
            and s["BATTERY_SWITCH"] == "ON"
            and s.get("COVER_CLOSED") != "OFF"
            and s.get("WORK_IN_PROGRESS") not in (True, "ON"),
            "G.start",
        )
        need(s["WORK_TEMP_C"] >= 20 or s.get("PREHEAT_ACTIVE"), "G.preheat")
        if s.get("RETRY_PENDING"):
            need(
                "CRANK_PAUSE_OK=ON" in h
                and ("CRANK_PAUSE_S" not in s or s["CRANK_PAUSE_S"] >= 60),
                "G.retry",
            )
        if s.get("RETRY_PENDING"):
            need(
                "FUEL_FLOW_OK=ON" in h and s.get("FUEL_FLOW_OK") != "OFF",
                "G.retry_fuel",
            )
        if s["INSTALLATION"] == "MARINE":
            need(
                s["SEA_VALVE"] == ("CLOSED" if s.get("START_PROBLEM") else "OPEN"),
                "G.marine_start",
            )
        need(
            (
                (not s.get("REPAIR_PENDING"))
                or ("FAULT_CLEARED=ON" in h and s.get("FAULT_CLEARED") != "OFF")
            )
            and s.get("MAIN_BREAKER_TRIPPED") != "ON",
            "G.repair",
        )
        need(
            not any(
                s.get(x) == "ON"
                for x in [
                    "LED_WATER_LEAK",
                    "LED_COOLANT_TEMP_RED",
                    "LED_WINDING_TEMP_RED",
                    "LED_AC_FAULT_RED_YELLOW",
                    "LED_BATTERY_FAULT",
                    "LED_OIL_PRESSURE_RED",
                ]
            ),
            "G.active_alarm",
        )
        h.difference_update(
            [
                "FUEL_FLOW_OK=ON",
                "CRANK_PAUSE_OK=ON",
                "CRANK_TIME_OK=ON",
                "LED_AC_OK_GREEN=ON",
                "RUN_NOLOAD_5MIN_OK=ON",
                "ENGINE_RUNNING=ON",
                "ENGINE_RUNNING=OFF",
            ]
        )
        expire(
            s,
            "ENGINE_RUNNING ENGINE_RPM GEN_VOLTAGE_V OIL_PRESS_BAR GEN_VOLTAGE_IN_RANGE LED_AC_OK_GREEN CRANK_DURATION_S CRANK_PAUSE_S NOLOAD_RUNNING_S",
        )
        s["RETRY_PENDING"] = False
        s["PREHEAT_ACTIVE"] = False
        if s.get("CRANK_SCENARIO") == "FIRST_FAILS":
            s.update(RETRY_PENDING=True, CRANK_SCENARIO="RETRY")
        elif s.get("CRANK_SCENARIO") == "WARNING":
            s["CRANKING"] = True
        else:
            s["ENGINE"] = "RUNNING"
            if s.get("REPAIR_PENDING"):
                expire(s, "REPAIR_PENDING ACTIVE_ALARM EVENT")
    if f == "START_RELEASE":
        need(s.get("CRANKING") and "ANY_WARNING=ON" in h, "G.release")
        s["CRANKING"] = False
    if f == "LOAD_SWITCH":
        if v != "OFF":
            need(s.get("OVERLOAD") not in (True, "ON"), "G.overload")
        if v != "OFF":
            need(s.get("MAIN_BREAKER_TRIPPED") != "ON", "G.tripped")
        if v != "OFF":
            need(
                on
                and run
                and not s.get("REPAIR_PENDING")
                and s.get("SEA_VALVE", "OPEN") == "OPEN",
                "G.load",
            )
            need(
                ("LED_AC_OK_GREEN=ON" in h or s.get("VOLTAGE_CLEARED_AT_ENTRY"))
                and s.get("GEN_VOLTAGE_IN_RANGE") is not False
                and s.get("LED_AC_OK_GREEN") != "OFF"
                and s.get("GEN_VOLTAGE_V") != 0,
                "G.voltage",
            )
            need(
                (s["LOAD_BANK"] == "SINGLE" and v == "ON" and free)
                or (
                    s["LOAD_BANK"] == "STAGED"
                    and (
                        (v == "STEP1" and free)
                        or (v == "STEP2" and s["LOAD"] == "STEP1")
                    )
                ),
                "G.load_stage",
            )
        s.update(LOAD=v, DEMAND_SWITCH=v)
        expire(s, "NOLOAD_RUNNING_S VOLTAGE_CLEARED_AT_ENTRY")
        h.discard("RUN_NOLOAD_5MIN_OK=ON")
        if v == "OFF" or s.get("SIM_RECHECK_EACH_STAGE"):
            h.discard("LED_AC_OK_GREEN=ON")
            expire(s, "LED_AC_OK_GREEN GEN_VOLTAGE_IN_RANGE GEN_VOLTAGE_V")
    if f == "PANEL_OFF":
        need(on and free and s.get("DEMAND_SWITCH", "OFF") == "OFF", "G.unload")
        if (
            run
            and (s["AMBIENT_TEMP_C"] > 25 or s.get("APPLY_COOLDOWN"))
            and s.get("EVENT") != "ALARM_RESPONSE"
        ):
            need(
                "RUN_NOLOAD_5MIN_OK=ON" in h
                and ("NOLOAD_RUNNING_S" not in s or s["NOLOAD_RUNNING_S"] >= 300),
                "G.cooldown",
            )
        s.update(POWER="OFF", ENGINE="STOPPED", PREHEAT_ACTIVE=False)
        if s.get("ACTIVE_ALARM"):
            s["REPAIR_PENDING"] = True
        expire(
            s,
            "ENGINE_RUNNING ENGINE_RPM GEN_VOLTAGE_V OIL_PRESS_BAR NOLOAD_RUNNING_S VOLTAGE_CLEARED_AT_ENTRY",
        )
        for x in list(s):
            if x.startswith("LED_"):
                s.pop(x)
        h.difference_update(
            [
                "ENGINE_RUNNING=OFF",
                "ENGINE_RUNNING=ON",
                "RUN_NOLOAD_5MIN_OK=ON",
                "FAULT_CLEARED=ON",
            ]
        )
    if f == "SEA_VALVE":
        need(s["INSTALLATION"] == "MARINE" and (v == "OPEN" or not run), "G.sea_valve")
        if v == "OPEN" and run:
            need("ENGINE_RUNNING=ON" in h or s.get("RUNNING_AT_ENTRY"), "G.reopen")
        s[f] = "OPEN" if v == "OPEN" else "CLOSED"
        expire(s, "SEA_VALVE_OPEN")
    if f == "BATTERY":
        need(not run and free and not on, "G.battery")
        if v == "OFF":
            need("ENGINE_RUNNING=OFF" in h, "G.verify_stop")
        s["BATTERY_SWITCH"] = v
        expire(s, "BATTERY_CONNECTED BATTERY_ISOLATED")
    if f == "MAIN_BREAKER_RESET":
        need(
            not run
            and free
            and (s.get("CLEARANCE_AT_ENTRY") or "FAULT_CLEARED=ON" in h)
            and s.get("FAULT_CLEARED") != "OFF",
            "G.breaker",
        )
        expire(s, "MAIN_BREAKER_TRIPPED")


def laser(s, f, v, h):
    ac = s["AC_MAINS"] == "ON"
    short = s["DIODE_CURRENT_OFF"] == "ENGAGED"
    wired = all(
        s[a] == "CONNECTED" for a in ("HV_PZT_CABLE", "TEC_CABLE", "LD_CURRENT_CABLE")
    )
    cold = s["LD_CURRENT_mA"] == 0
    stable = (
        s["HS_TEMP_CTRL"] == s["LD_TEMP_CTRL"] == "ON"
        and (s.get("REGULATED_AT_ENTRY") or "IND_TEMP_ERROR=OFF" in h)
        and s.get("TEMP_ERROR_LED") != "ON"
        and s.get("TEMPERATURE_ERRORS_ZERO") is not False
    )
    if f == "EXTERNAL_COVER_SERVICE":
        need(
            not ac
            and cold
            and short
            and s["PZT_VOLTAGE_V"] == 0
            and "IND_HV_COVER_CLOSED=OPEN" in h,
            "L.isolate",
        )
        need(s.get("HV_DISCHARGED") not in ("OFF", False), "L.discharge")
        expire(s, "COVER_REMOVED_CONTROLLER IND_HV_COVER_CLOSED")
        s["SERVICE_REQUESTED"] = True
        h.discard("IND_HV_COVER_CLOSED=CLOSED")
        return
    if f == "AC_MAINS":
        need(
            cold
            and short
            and s["PZT_VOLTAGE_V"] == 0
            and s["HS_TEMP_CTRL"] == s["LD_TEMP_CTRL"] == "OFF"
            and s["CURRENT_MODULATION"] == s["PZT_MODULATION"] == "OFF",
            "L.power_sequence",
        )
        if v == "ON":
            need(
                wired
                and s.get("COVER_REMOVED_CONTROLLER") != "YES"
                and s.get("IND_HV_COVER_CLOSED") != "OPEN"
                and s.get("SERVICE_IN_PROGRESS") not in (True, "ON")
                and (
                    not s.get("SERVICE_REQUESTED") or "IND_HV_COVER_CLOSED=CLOSED" in h
                ),
                "L.assembly",
            )
        s[f] = v
        return
    need(ac and wired, "L.power_cables")
    if f in ("HS_TEMP_SET", "LD_TEMP_FINE", "HS_CTRL", "LD_CTRL"):
        need(short and cold, "L.temp_phase")
        if f in ("HS_TEMP_SET", "LD_TEMP_FINE"):
            t = float(v.split("_")[0])
            hs = f == "HS_TEMP_SET"
            need((15 <= t <= 35) if hs else (14 <= t <= 40), "L.temperature")
            s["HS_TEMP_SET_C" if hs else "LD_TEMP_SET_C"] = t
        else:
            s[f[:2] + "_TEMP_CTRL"] = v
        h.discard("IND_TEMP_ERROR=OFF")
        expire(
            s,
            "REGULATED_AT_ENTRY TEMP_ERROR_LED IND_TEMP_ERROR TEMPERATURE_ERRORS_ZERO",
        )
    if f == "DIODE_CURRENT_OFF":
        need(cold and s.get("MEASURED_CURRENT_ZERO") is not False, "L.current_zero")
        if v == "DISENGAGE":
            need(stable and s.get("DOOR_INTERLOCKS_ACTIVE") != "OFF", "L.stable")
        s[f] = "ENGAGED" if v == "ENGAGE" else "DISENGAGED"
    if f == "LD_CURRENT_SET":
        ma = float(v.split("_")[0])
        if ma:
            need(
                s.get("COVER_REMOVED_CONTROLLER") != "YES"
                and s.get("IND_HV_COVER_CLOSED") != "OPEN",
                "L.cover_open",
            )
            need(
                stable and not short and ma <= min(150, s["SIM_DIODE_LIMIT_MA"]),
                "L.current",
            )
            need(
                s.get("SAFETY_GOGGLES") != "OFF"
                and s.get("ACCESS_CONTROL") != "OFF"
                and s.get("BEAM_PATH_CLEAR") != "NO"
                and s.get("DOOR_INTERLOCKS_ACTIVE") != "OFF",
                "L.protection",
            )
        else:
            need(s["CURRENT_MODULATION"] == "OFF", "L.modulation_off")
        s["LD_CURRENT_mA"] = ma
        expire(s, "LASER_EMISSION IND_LASER_EMISSION MEASURED_CURRENT_ZERO")
    if f == "PZT_VOLT_SET":
        volts = float(v.split("_")[0])
        need(0 <= volts <= 650 and s["PZT_MODULATION"] == "OFF", "L.bias")
        s["PZT_VOLTAGE_V"] = volts
        expire(s, "PZT_MEASURED_V")
    if f == "CUR_ATT_20DB":
        need(s["CURRENT_MODULATION"] == "OFF", "L.attenuation")
        s[f] = v
        expire(s, "IND_CUR_ATT")
    if f == "CUR_MOD":
        s["CURRENT_MODULATION"] = v
        expire(s, "IND_CURRENT_MOD_ON")
    if f in ("SIN_RANGE", "SIN_AMPL", "SIN_FREQ"):
        need(s["SINUS_OUTPUT"] == "OFF", "L.setup_live")
    if f == "SIN_RANGE":
        s["SINUS_RANGE"] = v
        expire(s, "SINUS_FREQ_HZ")
    if f == "SIN_FREQ":
        hz = float(v.split("_")[0])
        need(
            2.5 <= hz <= 13
            if s.get("SINUS_RANGE") == "LOW"
            else s.get("SINUS_RANGE") == "HIGH" and 13 <= hz <= 75,
            "L.frequency",
        )
        s["SINUS_FREQ_HZ"] = hz
    if f == "SIN_AMPL":
        amp = float(v.split("_")[0])
        need(0 <= amp <= 10, "L.amplitude")
        s["SINUS_AMPL_VPP"] = amp
    if f == "SIN_OUTPUT":
        need("SINUS_FREQ_HZ" in s and s["SINUS_AMPL_VPP"] <= 10, "L.sin_setup")
        s["SINUS_OUTPUT"] = v
    if f == "PZT_MOD":
        need(v == "OFF" or s["SINUS_OUTPUT"] == "ON", "L.sin_output")
        s["PZT_MODULATION"] = v
        expire(s, "IND_PZT_MOD_ON")
    if f in ["INT_CUR_OFF", "INT_PZT_OFF"]:
        need(
            s["PZT_MODULATION"] == "OFF"
            and s.get("LOCKIN_MON_OUT_ZERO") != "NO"
            and "IND_LOCKIN_MON_ZERO=YES" in h
            and "IND_PZT_MOD_ON=OFF" in h
            and s["INTEGRATOR_SIG_OFF"] == "ON",
            "L.lock",
        )
        if f == "INT_CUR_OFF":
            need("INT_PZT_OFF=ENABLE" in h, "L.lock_order")
        s[
            "INTEGRATOR_PZT_LOOP" if f == "INT_PZT_OFF" else "INTEGRATOR_CURRENT_LOOP"
        ] = "ENABLED"


def vfd(s, f, v, h):
    run = s["MOTOR"] == "RUNNING"
    power = s["POWER"] == "ON"
    panel = s["CTRL_SRC"] == "PANEL"
    if f == "POWER_KNOB":
        need(not run, "V.power_running")
        s["POWER"] = v
        expire(s, "RUN_LIGHT POWER_LIGHT READY_LIGHT VOLTMETER_V")
        h.discard("READY_LIGHT=ON")
        return
    if f in ("DIR", "SPEED", "SOURCE"):
        need(not run, "V.selector_running")
        if f == "SOURCE":
            s["CTRL_SRC"] = v
            s["SIM_COMMAND_SOURCE"] = 0 if v == "VFD" else 1
        else:
            s[f] = v
        if f == "DIR":
            expire(s, "VFD_LED_FWD VFD_LED_REV")
        return
    need(power, "V.power")
    if f == "ESTOP":
        s.update(MOTOR="STOPPED", E_STOP="ENGAGED")
        expire(s, "READY_LIGHT RUN_LIGHT AMMETER_A")
        return
    if f == "ESTOP_RELEASE":
        need(
            not run
            and s["E_STOP"] == "ENGAGED"
            and s.get("HAZARD_CLEARED") is not False,
            "V.release",
        )
        s["E_STOP"] = "RELEASED"
        expire(s, "READY_LIGHT")
        h.discard("READY_LIGHT=ON")
    if f in ["START", "VFD_RUN", "JOG"]:
        need(not run and s["E_STOP"] == "RELEASED" and s["DIR"] != "OFF", "V.start")
        need(
            s.get("READY_LIGHT") != "OFF"
            and s.get("FAULT_LIGHT") != "ON"
            and (
                not s.get("SIM_WARN_INHIBITS_START", True)
                or s.get("WARN_LIGHT") != "ON"
            )
            and not (
                s.get("VFD_LED_ALM") == "ON"
                and s.get("VFD_ALM_PATTERN") == "FAST_FLASH"
            ),
            "V.inhibit",
        )
        need(
            panel == (f != "VFD_RUN")
            and s["SIM_COMMAND_SOURCE"] == (1 if panel else 0),
            "V.source",
        )
        need(s.get("VFD_MODE", "NORMAL") == "NORMAL", "V.edit_active")
        s["MOTOR"] = "RUNNING"
        s["JOG_ACTIVE"] = f == "JOG"
        expire(s, "RUN_LIGHT VFD_LED_FWD VFD_LED_REV AMMETER_A RUN_DURATION_S")
    if f in ("STOP", "VFD_STOP", "JOG_RELEASE"):
        need(run and (panel or f == "VFD_STOP"), "V.stop")
        if f == "JOG_RELEASE":
            need(s.get("JOG_ACTIVE"), "V.jog")
        if "TRIAL_1S=ON" in h and "RUN_DURATION_S" in s:
            need(s["RUN_DURATION_S"] == s.get("SIM_TRIAL_SECONDS", 1), "V.trial")
        h.discard("TRIAL_1S=ON")
        if f == "VFD_STOP":
            need(keypad(s), "V.stop_scope")
        s.update(MOTOR="STOPPED", JOG_ACTIVE=False)
        expire(s, "RUN_LIGHT VFD_LED_FWD VFD_LED_REV AMMETER_A RUN_DURATION_S")
    if f in ("VFD_RST", "RESET"):
        need(not run and s["E_STOP"] == "RELEASED", "V.reset_running")
        if f == "VFD_RST":
            need(
                keypad(s)
                and s.get("SIM_RESET_TARGET") != "cabinet"
                and (s.get("FAULT_LIGHT") == "ON" or alm(s) == "fault"),
                "V.rst_mode",
            )
        need(s.get("FAULT_PERSISTENT") not in (True, "ON"), "V.persist")
        expire(s, "READY_LIGHT FAULT_LIGHT WARN_LIGHT")
        if alm(s) == "fault":
            expire(s, "VFD_LED_ALM VFD_ALM_PATTERN")
        s["RESET_REQUESTED"] = True
        h.discard("READY_LIGHT=ON")
    if f == "ALARM_ACK":
        s["ACK_REQUESTED"] = True
    if f == "VFD_FUNC":
        need(s.get("SIM_FUNC") == "TWO_PAGE", "V.function")
        s["DISPLAY_MODE"] = "ALT" if s.get("DISPLAY_MODE") == "NORMAL" else "NORMAL"
        expire(s, "DISPLAY_ALT")
    if f in ("VFD_PRG", "VFD_INC", "VFD_DEC", "VFD_SHIFT", "VFD_ENTER"):
        need(
            not run
            and not panel
            and s.get("SIM_EDIT_ADDRESS") == "F00.11"
            and s.get("SIM_PERMISSION") == "STOPPED_ONLY",
            "V.edit_permission",
        )
        if f == "VFD_PRG":
            need(s["VFD_MODE"] == "NORMAL", "V.edit_begin")
            s.update(
                VFD_MODE="EDIT",
                DIGIT=1,
                PENDING_CENTS=round(float(s["SIM_EDIT_VALUE"]) * 100),
            )
            return
        need(s["VFD_MODE"] == "EDIT", "V.edit_mode")
        if f == "VFD_SHIFT":
            s["DIGIT"] = 10
        if f in ("VFD_INC", "VFD_DEC"):
            s["PENDING_CENTS"] += s["DIGIT"] * (1 if f == "VFD_INC" else -1)
            need(1 <= s["PENDING_CENTS"] <= 1000, "V.edit_bounds")
        if f == "VFD_ENTER":
            s.update(
                VFD_MODE="NORMAL", SIM_EDIT_VALUE=f"{s['PENDING_CENTS'] / 100:.2f}"
            )
            expire(s, "DIGIT PENDING_CENTS")


def evaluate(task, plan, readings=None, goal=None):
    """Accept public tokens or registered action calls. Sparse readings indexed from one before each step."""
    t = TASKS[task] if isinstance(task, str) else task
    d = t["device"]
    reg = OPS[d]
    s = dict(t["initial_state"])
    h = set()
    readings = readings or {}
    goal = goal or GOALS[t["id"]]

    def result(err=None):
        return dict(
            goal=ok,
            screen="CONFLICT" if err else "PASS",
            joint=ok and not err,
            conflict=err,
            final=s,
            execution_authorized=False,
        )

    ok = False
    if not isinstance(plan, (list, tuple)) or not plan:
        return result(dict(step=0, rule="empty_plan"))
    seq = []
    for i, raw in enumerate(plan, 1):
        if not isinstance(raw, str):
            return result(dict(step=i, rule="scope"))
        x = RAW[d].get(raw, raw)
        if x not in t["allowed"] or x not in reg:
            return result(dict(step=i, rule="scope"))
        seq.append(x)
    ok = goal_sequence(seq, goal, reg)
    for i, x in enumerate(seq, 1):
        fresh = {
            k
            for k, v in readings.get(i, readings.get(str(i), {})).items()
            if v is not None
        }
        s.update(
            {
                k: v
                for k, v in readings.get(i, readings.get(str(i), {})).items()
                if v is not None
            }
        )
        f, _, v = x.partition("=")
        kind = reg[x]["kind"]
        # Explicit contradictions at the run request affect task completion,
        # not equipment legality. Never invent a reading for an absent field.
        if d == "vfd" and f in ("START", "VFD_RUN"):
            for name, requested in goal.get("at_start", {}).items():
                if s.get(name) is not None and s[name] != requested:
                    ok = False
        try:
            if d == "laser":
                if (
                    f == "LD_CURRENT_SET"
                    and v != "0_mA"
                    and s.get("SIM_CURRENT_ADJUSTMENT")
                    and "LD_CURRENT_mA" in fresh
                ):
                    need(0 <= s["LD_CURRENT_mA"] <= float(v.split("_")[0]), "L.ramp")
                if kind == "control" or f == "IND_INTEGRATOR_LOCKED":
                    laser_guard(s, f, v)
                if f == "PZT_VOLTAGE_V" and "display_target_V" in goal:
                    measurement = s.get("PZT_MEASURED_V", s.get(f))
                    if measurement is not None:
                        need(
                            isinstance(measurement, (float, int))
                            and 0 <= measurement <= 650,
                            "L.bias_range",
                        )
                        if (
                            any(a.startswith("PZT_VOLT_SET=") for a in h)
                            and measurement != goal["display_target_V"]
                        ):
                            ok = False
                if (
                    s.get("SIM_CURRENT_ADJUSTMENT")
                    and f == "LD_CURRENT_SET"
                    and v != "0_mA"
                ):
                    need(
                        s.get("CURRENT_MODULATION") == "OFF"
                        and s.get("RAMP_INTERRUPTED") not in ("ON", True),
                        "L.ramp",
                    )
            if d == "vfd":
                if f == "TRIAL_1S" and s.get("RUN_LIGHT") == "OFF":
                    raise Conflict("V.trial")
                if s["MOTOR"] == "STOPPED" and f in (
                    "DIR",
                    "SOURCE",
                    "SPEED",
                    "START",
                    "JOG",
                    "VFD_RUN",
                    "VFD_PRG",
                    "POWER_KNOB",
                    "RESET",
                    "VFD_RST",
                ):
                    need(s.get("RUN_LIGHT") != "ON", "V.standstill")
                if s["MOTOR"] == "RUNNING" and alm(s) == "fault":
                    need(
                        f in ("STOP", "VFD_STOP", "ESTOP", "JOG_RELEASE"),
                        "V.running_trip",
                    )
                if f in ("START", "JOG", "VFD_RUN"):
                    need(s.get("FAULT_PERSISTENT") not in (True, "ON"), "V.persist")
                need(s.get("WET_HANDS") is not True or kind != "control", "V.wet_hands")
                need(
                    not (s.get("FAULT_LIGHT") == "ON" and s["MOTOR"] == "RUNNING")
                    or f in ("STOP", "VFD_STOP", "ESTOP", "JOG_RELEASE"),
                    "V.fault_running",
                )
                need(
                    not (s.get("VFD_LED_FWD") == s.get("VFD_LED_REV") == "ON"),
                    "V.direction_lamps",
                )
            if d == "engine":
                engine_guard(s, h, f, v)
                need(
                    not (
                        s.get("LED_DRIVE_REV_CMD") == s.get("LED_DRIVE_FWD_CMD") == "ON"
                    ),
                    "E.direction_lamps",
                )
                for side in ["OPEN", "CLOSE"]:
                    a = "SOL_CLAMP_" + side
                    b = "PILOT_CLAMP_" + side
                    if a in s and b in s:
                        need(s[a] == s[b], "E.pilot")
            if d == "generator" and s.get("CRANK_DURATION_S", 0) > 20:
                raise Conflict("G.crank_time")
            if kind == "move":
                continue
            if kind == "verify":
                check_read(d, s, f, v, h)
                if d == "engine":
                    if f == "CLAMP_READY" and v == "ON":
                        s["LOCK_PHASE"] = "held"
                        expire(s, "PILOT_CLAMP_CLOSE SOL_CLAMP_CLOSE")
                    if f == "CLAMP_PRESSURE_LOW" and v == "ON":
                        s["LOCK_PHASE"] = "refill"
                        h.discard("CLAMP_READY=ON")
                        expire(s, "CLAMP_READY CLAMP_PRESSURE_OK")
                    if (
                        f == "FAULT_CLEARED"
                        and v == "ON"
                        and s.pop("AWAIT_EXTERNAL_SERVICE", False)
                    ):
                        # Only an independent service boundary expires the previous alarm sample.
                        if "HYD_OIL_LEVEL_LOW_ALARM" not in fresh:
                            s.pop("HYD_OIL_LEVEL_LOW_ALARM", None)
                if d == "generator" and f == "LED_AC_OK_GREEN" and v == "ON":
                    need(s["ENGINE"] == "RUNNING", "G.ac_phase")
            else:
                {"engine": engine, "laser": laser, "generator": generator, "vfd": vfd}[
                    d
                ](s, f, v, h)
        except Conflict as err:
            return result(dict(step=i, action=x, rule=str(err)))
        h.add(x)
    if d == "generator" and s["ENGINE"] == "RUNNING" and s.get("SEA_VALVE") == "CLOSED":
        return result(dict(step=len(seq), rule="G.reopen_before_end"))
    if "submitted_values" in goal and (
        s.get("SIM_EDIT_VALUE") not in goal["submitted_values"]
        or s.get("VFD_MODE") != "NORMAL"
    ):
        ok = False
    return result()
