const { spawn } = require('child_process');
const path = require('path');
const os = require('os');

const isWindows = process.platform === 'win32';
const rootDir = __dirname;
const backendDir = path.join(rootDir, 'backend');
const frontendDir = path.join(rootDir, 'Frontend');

const pythonExe = isWindows
  ? path.join(backendDir, '.venv', 'Scripts', 'python.exe')
  : path.join(backendDir, '.venv', 'bin', 'python');

const npmCmd = isWindows ? 'npm.cmd' : 'npm';

console.log('🚀 Starting DeskPilot (Backend + Frontend)...');
console.log(`Backend Python: ${pythonExe}`);
console.log(`Frontend dir:   ${frontendDir}`);

// 1. Launch Backend (FastAPI + Uvicorn on port 8000)
const backend = spawn(
  pythonExe,
  ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000', '--reload'],
  {
    cwd: backendDir,
    stdio: 'pipe',
    shell: false,
    env: { ...process.env, PYTHONPATH: backendDir }
  }
);

backend.stdout.on('data', (data) => {
  process.stdout.write(`\x1b[34m[backend]\x1b[0m ${data}`);
});

backend.stderr.on('data', (data) => {
  process.stderr.write(`\x1b[31m[backend]\x1b[0m ${data}`);
});

// 2. Launch Frontend (Vite on port 3000)
const frontend = spawn(
  npmCmd,
  ['run', 'dev'],
  {
    cwd: frontendDir,
    stdio: 'pipe',
    shell: isWindows
  }
);

frontend.stdout.on('data', (data) => {
  process.stdout.write(`\x1b[32m[frontend]\x1b[0m ${data}`);
});

frontend.stderr.on('data', (data) => {
  process.stderr.write(`\x1b[33m[frontend]\x1b[0m ${data}`);
});

function cleanup() {
  console.log('\n🛑 Shutting down DeskPilot...');
  if (backend && !backend.killed) {
    if (isWindows) {
      spawn('taskkill', ['/pid', backend.pid, '/f', '/t']);
    } else {
      backend.kill('SIGTERM');
    }
  }
  if (frontend && !frontend.killed) {
    if (isWindows) {
      spawn('taskkill', ['/pid', frontend.pid, '/f', '/t']);
    } else {
      frontend.kill('SIGTERM');
    }
  }
  process.exit(0);
}

process.on('SIGINT', cleanup);
process.on('SIGTERM', cleanup);
process.on('exit', cleanup);
