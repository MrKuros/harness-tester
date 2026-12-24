#!/usr/bin/env bash
# The main step of action.yml: explore, then put the result on the job's summary page.
out="$RUNNER_TEMP/ht/out"
rm -rf "${out:?}"  # from an earlier use in the same job
mkdir -p "$out"
log="$RUNNER_TEMP/ht/log.txt"
harness=()
# The workflow's author wrote it: split it as a shell would. The new line keeps a comment at its end from hiding the `)`.
eval "harness=($HT_ACTION_COMMAND"$'\n)' 2> "$log"
[ -s "$log" ] && cat "$log"
flags=(--scenario "$HT_ACTION_SCENARIO" --runs "$HT_ACTION_RUNS")
[ -n "$HT_ACTION_JOBS" ] && flags+=(--jobs "$HT_ACTION_JOBS")
[ -n "$HT_ACTION_MODEL_DELAY" ] && flags+=(--model-delay "$HT_ACTION_MODEL_DELAY")
unset HT_ACTION_COMMAND HT_ACTION_SCENARIO HT_ACTION_RUNS HT_ACTION_JOBS HT_ACTION_MODEL_DELAY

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
  if [ "$code" = 1 ] && [ -f "$out/$repro" ]; then
    echo "To replay it, put \`$repro\` in the folder the command runs in, then: \`harness-tester replay $repro\`"
    echo
    echo "To install the tester: \`uv tool install git+https://github.com/MrKuros/harness-tester@v0.18.0\`"
  fi
} >> "$GITHUB_STEP_SUMMARY"
exit "$code"
