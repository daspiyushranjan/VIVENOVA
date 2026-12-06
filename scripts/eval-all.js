const { spawnSync } = require('child_process');
const path = require('path');

const isWin = process.platform === 'win32';
const rootDir = path.resolve(__dirname, '..');
const npmCmd = isWin ? 'npm.cmd' : 'npm';

const steps = [
  { name: 'RAG Evaluation', cmd: npmCmd, args: ['run', 'eval:rag'] },
  { name: 'Agent Guardrails Evaluation', cmd: npmCmd, args: ['run', 'eval:agent'] },
  { name: 'Triage & Sentiment Evaluation', cmd: npmCmd, args: ['run', 'eval:triage'] },
  { name: 'Agent Console Real-Model Scenarios', cmd: npmCmd, args: ['run', 'eval:console'] },
];

const summary = [];
let allPassed = true;

for (const step of steps) {
  console.log(`\n${'='.repeat(80)}`);
  console.log(`RUNNING: ${step.name}`);
  console.log(`${'='.repeat(80)}`);
  const start = Date.now();
  const res = spawnSync(step.cmd, step.args, {
    cwd: rootDir,
    stdio: 'inherit',
    shell: isWin,
  });
  const sec = ((Date.now() - start) / 1000).toFixed(1);
  const ok = res.status === 0;
  if (!ok) allPassed = false;
  summary.push({ name: step.name, ok, sec });
}

console.log(`\n${'='.repeat(80)}`);
console.log('ALL EVALUATIONS SUMMARY');
console.log(`${'='.repeat(80)}`);
for (const s of summary) {
  console.log(`${s.ok ? 'PASS' : 'FAIL'} | ${s.name.padEnd(40)} | ${s.sec}s`);
}
console.log(`${'='.repeat(80)}`);
process.exit(allPassed ? 0 : 1);
