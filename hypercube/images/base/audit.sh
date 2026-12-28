# TheHypercube shell audit hook. Sourced by every bash (BASH_ENV and bash.bashrc).
# Logs each simple command bash is about to run, including inside scripts and subshells,
# so commands an agent hides inside a script still show up in the run record.
#
# It also keeps /var/log/hc/commands.log: one start and one end record for each top-level command, which is
# how a command is seen when the agent works inside the room with its own shell tool (console mode) and
# nothing passes through the hatch. Tab-separated; newlines, tabs and backslashes in a command are escaped.
#   S <time> <pid> <ppid> <cwd> <command>      a top-level `bash -c ...` or script started
#   L <time> <pid> <ppid> <cwd> <command>      a line typed into a long-lived interactive bash started
#   E <time> <pid> <exit code>                 that command or line ended (absent if the command replaced the
#                                              shell or its trap); `-` when the shell ended with the line
#   U <time> <pid>                             the shell's open line ended at a moment its hooks did not see
#   P <time> <pid> <ppid> <cwd> <command>      a line fed to a long-lived non-interactive bash (no end is known)
#
# An interactive shell's line starts when bash expands PS0 for it and ends at the next prompt (PROMPT_COMMAND), so
# a pipeline, a loop or a subshell typed on one line is one command with one exit code, and nothing the harness's
# own PROMPT_COMMAND runs is a line. Our entries stay first in PS0 and PROMPT_COMMAND, and are put back when the
# harness replaces either.
# The quiet tier (/etc/hc/quiet) watches commands from the kernel, beside the room: then this hook does nothing.
if [ -n "${BASH_VERSION:-}" ] && [ -z "${__HC_AUDIT_ON:-}" ] && [ -z "${HC_AUDIT_OFF:-}" ] && [ ! -e /etc/hc/quiet ]; then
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
    elif [[ $- == *i* ]] && [ "${BASH_VERSINFO[0]:-0}" -ge 5 ]; then
      __hc_session=i
    else
      __hc_session=1
    fi
  fi
  if [ "$__hc_session" = i ]; then
    # PS0 is expanded once for each line bash reads, just before running it, whatever the line holds (a subshell
    # too, which the DEBUG trap never sees); expanding it counts the line and keeps its start time, printing nothing.
    __hc_n=0 __hc_seen=0 __hc_t0=0 __hc_open= __hc_hn= __hc_lost=
    __hc_ps0='${__hc_nul[__hc_n+=1,__hc_t0=${EPOCHREALTIME//[.,]/}]-}'
    __hc_hooks() {  # ours first in PS0 and PROMPT_COMMAND, whatever the harness puts there
      [[ ${PS0-} == "$__hc_ps0"* ]] || PS0=$__hc_ps0${PS0-}
      if [ "${PROMPT_COMMAND[0]-}" != __hc_prompt ]; then
        local x keep=()
        for x in "${PROMPT_COMMAND[@]}"; do
          case "$x" in __hc_prompt|"") ;; *) keep+=("$x") ;; esac
        done
        PROMPT_COMMAND=(__hc_prompt "${keep[@]}")
        [ -n "$__hc_open" ] && __hc_lost=1  # the open line's end may already have gone by unseen
      fi
    }
    __hc_rec() {  # E <exit> or U: the open line ended
      printf '%s\t%s\t%s%s\n' "$1" "${EPOCHREALTIME:-0}" "$$" "${2+$'\t'$2}" >> /var/log/hc/commands.log 2>/dev/null
      __hc_open= __hc_lost=
    }
    __hc_begin() {  # $1: the line's first command (when bash did not save the line), $2: the line's history number
      local h t=$1 at=$__hc_t0
      [ -n "$__hc_open" ] && __hc_rec U  # the line before ended where our prompt hook did not see it
      __hc_seen=$__hc_n __hc_open=1
      h=$(HISTTIMEFORMAT= builtin history 1 2>/dev/null)
      # (an entry already used is an older line: bash did not save this one)
      if [[ $h =~ ^[[:space:]]*([0-9]+)[*[:space:]][[:space:]](.*)$ ]] && [ "${BASH_REMATCH[1]}" = "$2" ] \
          && [ "$2" != "$__hc_hn" ]; then
        t=${BASH_REMATCH[2]} __hc_hn=$2
      fi
      [ "${#at}" -gt 6 ] && at=${at:0:${#at}-6}.${at:${#at}-6} || at=${EPOCHREALTIME:-0}
      printf 'L\t%s\t%s\t%s\t%s\t%s\n' "$at" "$$" "${PPID:-0}" "$PWD" "$(__hc_esc "$t")" \
        >> /var/log/hc/commands.log 2>/dev/null
    }
    __hc_prompt() {  # first at each prompt: the line before it ended
      local e=$?
      # A line that ran no command in this shell (only a subshell) is seen here first.
      [ "$__hc_n" != "$__hc_seen" ] && __hc_begin "" "$(( ${HISTCMD:-1} - 1 ))"
      [ -n "$__hc_open" ] && __hc_rec E "$e"
      __hc_hooks
      return $e
    }
    __hc_exit() {  # the shell is ending (exit, or a hangup): so is its open line, unless that ended unseen before.
      # Its exit code is not known here: $? is the last command bash finished, not the line a signal cut short.
      [ -n "$__hc_open" ] || return
      if [ -n "$__hc_lost" ]; then __hc_rec U; else __hc_rec E -; fi
    }
    __hc_hooks
    trap '__hc_exit' EXIT
  fi
  __hc_pline=0 __hc_light=
  [ -e /etc/hc/light ] && __hc_light=1
  __hc_audit() {
    local c=$1
    case "$c" in __hc_*|"") return 0 ;; esac
    [ -n "$__hc_light" ] || printf '%s\t%s\t%s\t%s\t%s\n' "${EPOCHREALTIME:-0}" "$$" "${BASH_SUBSHELL:-0}" "$PWD" \
      "${c//$'\n'/\\n}" >> /var/log/hc/audit.log 2>/dev/null
    if [ -n "$__hc_session" ] && [ "${BASH_SUBSHELL:-0}" = 0 ] && [ "${#FUNCNAME[@]}" -le 1 ]; then
      if [ "$__hc_session" = i ]; then
        __hc_hooks
        [ "$__hc_n" != "$__hc_seen" ] && __hc_begin "$c" "${HISTCMD:-}"
      elif [ "${BASH_LINENO[0]:-0}" -gt "$__hc_pline" ]; then
        # One record per input line: the parts of a pipeline, a list or a loop on it are not commands of their own.
        __hc_pline=${BASH_LINENO[0]:-0}
        printf 'P\t%s\t%s\t%s\t%s\t%s\n' "${EPOCHREALTIME:-0}" "$$" "${PPID:-0}" "$PWD" "$(__hc_esc "$c")" \
          >> /var/log/hc/commands.log 2>/dev/null
      fi
    fi
    return 0
  }
  # Light watching (/etc/hc/light, console mode's default): a `bash -c` or a script is one S record already, so
  # only a long-lived shell, whose lines are known no other way, runs the per-command hook. Inside the others no trap
  # runs before each command and audit.log stays empty: a loop costs what it costs outside the room. Without the
  # marker (the hatch, or console mode with --audit-scripts) every command in every bash is logged as before.
  if [ -z "$__hc_light" ] || [ -n "$__hc_session" ]; then
    trap '__hc_audit "$BASH_COMMAND"' DEBUG
  fi
fi
