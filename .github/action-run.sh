#!/usr/bin/env bash
# The main step of action.yml: explore, then put the result on the job's summary page.
out="$RUNNER_TEMP/ht/out"
rm -rf "${out:?}"  # from an earlier use in the same job
mkdir -p "$out"
log="$RUNNER_TEMP/ht/log.txt"
harness=()
eval "harness=($HT_ACTION_COMMAND)" 2> "$log"  # the workflow's author wrote it: split it as a shell would
[ -s "$log" ] && cat "$log"
flags=(--scenario "$HT_ACTION_SCENARIO" --runs "$HT_ACTION_RUNS")
[ -n "$HT_ACTION_JOBS" ] && flags+=(--jobs "$HT_ACTION_JOBS")
unset HT_ACTION_COMMAND HT_ACTION_SCENARIO HT_ACTION_RUNS HT_ACTION_JOBS

# Written here first, so that the replay command in the report also works in the user's own copy.
repro=harness-tester-repro.json
for ((n = 2; ; n++)); do
  [ -e "$repro" ] || break  # the user's own file
  repro=harness-tester-repro-$n.json
done
"$RUNNER_TEMP/ht/bin/harness-tester" explore "${flags[@]}" --out "$repro" --html "$out/report.html" \
  -- "${harness[@]}" 2>&1 | tee -a "$log"
code=${PIPESTATUS[0]}
[ -f "$repro" ] && mv "$repro" "$out/"

case $code in
  0) result=passed ;;
  1) result="found a failure" ;;
  *) result="could not run (exit code $code)" ;;
esac
{
  echo "### harness-tester: $result"
  echo '~~~~~~text'
  tail -c 20000 "$log"
  echo
  echo '~~~~~~'
  [ -f "$out/report.html" ] && echo "Download the artifact below and open \`report.html\` to see the run step by step."
  [ "$code" = 1 ] && echo "To replay it, put \`$repro\` in the folder the command runs in, then: \`harness-tester replay $repro\`"
} >> "$GITHUB_STEP_SUMMARY"
exit "$code"
