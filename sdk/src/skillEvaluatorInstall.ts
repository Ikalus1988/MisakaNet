import { exec } from 'child_process';
import * as fs from 'fs';
import * as path from 'path';

export interface InstallOptions {
  /** Root path of the Alpine filesystem (e.g., container root) */
  rootPath: string;
  /** Number of retry attempts for package installation */
  retryAttempts?: number;
}

export interface InstallResult {
  success: boolean;
  error?: string;
}

/**
 * Executes a command and returns a promise that resolves with stdout/stderr.
 * This function is exported solely for testing/mocking purposes.
 */
export function execCommand(
  cmd: string,
  args: string[],
  opts: { cwd?: string }
): Promise<{ stdout: string; stderr: string }> {
  return new Promise((resolve, reject) => {
    const child = exec([cmd, ...args].join(' '), { cwd: opts.cwd }, (error, stdout, stderr) => {
      if (error) {
        reject(error);
      } else {
        resolve({ stdout, stderr });
      }
    });
    // Forward child stdout/stderr for debugging (optional)
    child.stdout?.pipe(process.stdout);
    child.stderr?.pipe(process.stderr);
  });
}

/**
 * Installs the NVIDIA SkillEvaluator on an Alpine Linux environment.
 *
 * Steps:
 *   1. Verify that essential Alpine directories exist under the provided root.
 *   2. Run `apk update`.
 *   3. Install the `skill-evaluator` package via `apk add`.
 *   4. Optionally retry the package install on failure.
 */
export async function installSkillEvaluator(
  opts: InstallOptions
): Promise<InstallResult> {
  const { rootPath, retryAttempts = 0 } = opts;

  // 1️⃣ Verify required directories exist
  const required = ['etc', 'usr/bin', 'var/lib'];
  for (const dir of required) {
    const full = path.join(rootPath, dir);
    try {
      const stat = fs.statSync(full);
      if (!stat.isDirectory()) {
        return { success: false, error: `required path exists but is not a directory: ${full}` };
      }
    } catch (e) {
      return { success: false, error: `missing required directory: ${full}` };
    }
  }

  // 2️⃣ apk update
  try {
    await execCommand('apk', ['update'], { cwd: rootPath });
  } catch (e: any) {
    return { success: false, error: `apk update failed: ${e.message}` };
  }

  // 3️⃣ apk add skill-evaluator with retry logic
  let attempts = 0;
  const maxAttempts = retryAttempts + 1; // initial attempt + retries
  while (attempts < maxAttempts) {
    try {
      await execCommand('apk', ['add', '--no-cache', 'skill-evaluator'], { cwd: rootPath });
      return { success: true };
    } catch (e: any) {
      attempts++;
      if (attempts >= maxAttempts) {
        return { success: false, error: `apk add failed after ${attempts} attempts: ${e.message}` };
      }
      // simple back‑off before retrying
      await new Promise((r) => setTimeout(r, 200));
    }
  }
  // Should never reach here
  return { success: false, error: 'unexpected installation flow' };
}
