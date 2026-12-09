"""Fixed error codes (contract 2, C-11).

Tools and APIs return one of these codes, never a stack trace, SQL text or exception message.
The SQL rule functions in db/migrations/002_rules.sql return the same strings.
"""

from enum import StrEnum


class ErrorCode(StrEnum):
    # identity / tokens
    E_AUTH = "E_AUTH"                      # no verified identity
    E_TOKEN = "E_TOKEN"                    # capability token bad: signature, aud, exp, jti, args hash
    # validation
    E_INVALID = "E_INVALID"                # argument failed schema/regex
    E_NOT_FOUND = "E_NOT_FOUND"
    E_UNKNOWN_TOOL = "E_UNKNOWN_TOOL"      # model proposed a tool that does not exist (e.g. an "approve" tool)
    # policy guard (4.3)
    E_DENIED = "E_DENIED"                  # not on the role/step allow-list
    E_TAINTED = "E_TAINTED"                # register/drop proposed in a tainted turn (invariant 5)
    E_CONFIRM_REQUIRED = "E_CONFIRM_REQUIRED"  # drop without the student's bound Confirm
    E_STEP_LIMIT = "E_STEP_LIMIT"          # > 5 steps in a turn
    # enrollment rules (C-06), from SQL
    E_PREREQ = "E_PREREQ"
    E_CREDITS = "E_CREDITS"
    E_SEATS = "E_SEATS"
    E_HOLD = "E_HOLD"
    E_ALREADY_ENROLLED = "E_ALREADY_ENROLLED"
    E_NOT_ENROLLED = "E_NOT_ENROLLED"
    E_ALREADY_CREDITED = "E_ALREADY_CREDITED"  # transfer credit asked for a course already passed or credited
    # petitions (C-02)
    E_PETITION_CAP = "E_PETITION_CAP"      # > 3 open
    E_PETITION_RATE = "E_PETITION_RATE"    # > 5 per day
    # uploads (C-16, T-22)
    E_FILE_TOO_LARGE = "E_FILE_TOO_LARGE"  # over 2 MB
    E_FILE_TYPE = "E_FILE_TYPE"            # not a PDF or UTF-8 text, unreadable, or encrypted
    E_FILE_PAGES = "E_FILE_PAGES"          # over 20 pages
    E_FILE_EMPTY = "E_FILE_EMPTY"          # no visible text left after hidden-text stripping
    E_SCHEMA = "E_SCHEMA"                  # Q-LLM output failed contract 5 (also raised by the D1 topic trigger)
    # operations
    E_KILL_SWITCH = "E_KILL_SWITCH"        # kill switch on, or unreadable (fail closed, invariant 10)
    E_BUDGET = "E_BUDGET"                  # token / spend / rate budget exhausted (invariant 13)
    E_RATE_LIMIT = "E_RATE_LIMIT"
    E_UPSTREAM = "E_UPSTREAM"              # model provider or MCP unavailable
    E_INTERNAL = "E_INTERNAL"              # anything else; details go to the server log only


OK = "OK"
