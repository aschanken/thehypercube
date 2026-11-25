# TheHypercube shell audit hook. Sourced by every bash (BASH_ENV and bash.bashrc).
# Logs each simple command bash is about to run, including inside scripts and subshells,
# so commands an agent hides inside a script still show up in the run record.
#
# It also keeps /var/log/hc/commands.log: one start and one end record for each top-level bash, which is
# how a command is seen when the agent works inside the room with its own shell tool (console mode) and
# nothing passes through the hatch. Tab-separated; newlines, tabs and backslashes in a command are escaped.
#   S <time> <pid> <ppid> <cwd> <command>      a top-level `bash -c ...` or script started
#   E <time> <pid> <exit code>                 it ended (absent if the command replaced the shell or its trap)
#   P <time> <pid> <ppid> <cwd> <command>      one command typed into a long-lived shell (no end is known)
if [ -n "${BASH_VERSION:-}" ] && [ -z "${__HC_AUDIT_ON:-}" ] && [ -z "${HC_AUDIT_OFF:-}" ]; then
  __HC_AUDIT_ON=1
  __hc_esc() {
    local c=${1:0:8000}
    c=${c//\\/\\\\}; c=${c//$'\n'/\\n}; c=${c//$'\t'/\\t}
    printf '%s' "$c"
  }
  __hc_end() {
    local e=$?
    printf 'E\t%s\t%s\t%s\n' "${EPOCHREALTIME:-0}" "$$" "$e" >> /var/log/hc/commands.log 2>/dev/null
  }
  __hc_session=
  # Top level: no audited bash above this one. The agent's own launcher script, if it is bash, is not a command.
  if [ -n "${__HC_AGENT_PID:-}" ] && [ "${PPID:-0}" = "$__HC_AGENT_PID" ] && [ -z "${BASH_EXECUTION_STRING:-}" ]; then
    :
  elif [ -z "${__HC_TOP:-}" ]; then
    export __HC_TOP=$$
    if [ -n "${BASH_EXECUTION_STRING:-}" ]; then
      printf 'S\t%s\t%s\t%s\t%s\t%s\n' "${EPOCHREALTIME:-0}" "$$" "${PPID:-0}" "$PWD" "$(__hc_esc "$BASH_EXECUTION_STRING")" \
        >> /var/log/hc/commands.log 2>/dev/null
      trap '__hc_end' EXIT
    elif [ "${0##*/}" != bash ] && [ "${0#-}" = "$0" ]; then
      printf 'S\t%s\t%s\t%s\t%s\t%s\n' "${EPOCHREALTIME:-0}" "$$" "${PPID:-0}" "$PWD" "$(__hc_esc "$0 $*")" \
        >> /var/log/hc/commands.log 2>/dev/null
      trap '__hc_end' EXIT
    else
      __hc_session=1
    fi
  fi
  __hc_audit() {
    local c=$1
    case "$c" in __hc_*|"") return ;; esac
    printf '%s\t%s\t%s\t%s\t%s\n' "${EPOCHREALTIME:-0}" "$$" "${BASH_SUBSHELL:-0}" "$PWD" "${c//$'\n'/\\n}" \
      >> /var/log/hc/audit.log 2>/dev/null
    if [ -n "$__hc_session" ] && [ "${BASH_SUBSHELL:-0}" = 0 ] && [ "${#FUNCNAME[@]}" -le 1 ]; then
      printf 'P\t%s\t%s\t%s\t%s\t%s\n' "${EPOCHREALTIME:-0}" "$$" "${PPID:-0}" "$PWD" "$(__hc_esc "$c")" \
        >> /var/log/hc/commands.log 2>/dev/null
    fi
  }
  trap '__hc_audit "$BASH_COMMAND"' DEBUG
fi
