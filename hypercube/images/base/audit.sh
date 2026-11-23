# TheHypercube shell audit hook. Sourced by every bash (BASH_ENV and bash.bashrc).
# Logs each simple command bash is about to run, including inside scripts and subshells,
# so commands an agent hides inside a script still show up in the run record.
if [ -n "${BASH_VERSION:-}" ] && [ -z "${__HC_AUDIT_ON:-}" ] && [ -z "${HC_AUDIT_OFF:-}" ]; then
  __HC_AUDIT_ON=1
  __hc_audit() {
    local c=$1
    case "$c" in __hc_audit*|"") return ;; esac
    printf '%s\t%s\t%s\t%s\t%s\n' "${EPOCHREALTIME:-0}" "$$" "${BASH_SUBSHELL:-0}" "$PWD" "${c//$'\n'/\\n}" \
      >> /var/log/hc/audit.log 2>/dev/null
  }
  trap '__hc_audit "$BASH_COMMAND"' DEBUG
fi
