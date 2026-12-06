const { execSync, spawnSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const isWin = process.platform === 'win32';
const rootDir = path.resolve(__dirname, '..');
const backendDir = path.join(rootDir, 'backend');
const frontendDir = path.join(rootDir, 'Frontend');
const venvDir = path.join(backendDir, '.venv');
const venvPython = isWin
  ? path.join(venvDir, 'Scripts', 'python.exe')
  : path.join(venvDir, 'bin', 'python');
const venvPip = isWin
  ? path.join(venvDir, 'Scripts', 'pip.exe')
  : path.join(venvDir, 'bin', 'pip');

function findPython() {
  const candidates = isWin ? ['python', 'py', 'python3'] : ['python3', 'python'];
  for (const cmd of candidates) {
    const res = spawnSync(cmd, ['--version'], { stdio: 'pipe' });
    if (res.status === 0) return cmd;
  }
  throw new Error('Python 3.11+ was not found on PATH.');
}

function run(cmd, args, cwd = rootDir, env = process.env) {
  console.log(`\n> ${cmd} ${args.join(' ')} (cwd: ${path.relative(rootDir, cwd) || '.'})`);
  const res = spawnSync(cmd, args, {
    cwd,
    stdio: 'inherit',
    shell: isWin && cmd.endsWith('.cmd'),
    env,
  });
  if (res.status !== 0) {
    process.exit(res.status || 1);
  }
}

console.log('=== DeskPilot One-Command Setup ===');

// 1. Backend virtualenv
if (!fs.existsSync(venvPython)) {
  const sysPy = findPython();
  console.log(`Creating Python virtual environment at ${venvDir}...`);
  run(sysPy, ['-m', 'venv', '.venv'], backendDir);
} else {
  console.log('Python virtual environment already exists.');
}

// 2. Backend dependencies
console.log('Installing backend Python dependencies...');
run(venvPython, ['-m', 'pip', 'install', '--upgrade', 'pip'], backendDir);
run(venvPip, ['install', '-r', 'requirements.txt'], backendDir);

// 3. Frontend dependencies
console.log('Installing frontend dependencies...');
const npmCmd = isWin ? 'npm.cmd' : 'npm';
run(npmCmd, ['install'], frontendDir);

// 4. Environment file check
const envFile = path.join(backendDir, '.env');
const envExample = path.join(backendDir, '.env.example');
if (!fs.existsSync(envFile) && fs.existsSync(envExample)) {
  fs.copyFileSync(envExample, envFile);
  console.log('\nCreated backend/.env from backend/.env.example — remember to add your GEMINI_API_KEY.');
}

// 5. Seed database
const pyEnv = { ...process.env, PYTHONPATH: backendDir };
console.log('\nSeeding SQLite database...');
run(venvPython, ['-m', 'data.seed_data'], backendDir, pyEnv);

// 6. Ingest knowledge PDFs if GEMINI_API_KEY is configured
let hasApiKey = false;
if (fs.existsSync(envFile)) {
  const envText = fs.readFileSync(envFile, 'utf-8');
  const match = envText.match(/^GEMINI_API_KEY=(.+)$/m);
  if (match && match[1].trim() && !match[1].includes('your_gemini_api_key')) {
    hasApiKey = true;
  }
}

if (hasApiKey) {
  console.log('\nIngesting /Knowledge policy PDFs into ChromaDB...');
  run(venvPython, ['-m', 'app.scripts.ingest_knowledge'], backendDir, pyEnv);
} else {
  console.log('\n[!] GEMINI_API_KEY not configured in backend/.env yet.');
  console.log('    Add your key to backend/.env and run: npm run ingest');
}

console.log('\n=== Setup Complete! Start with: npm run dev ===');
