import { jest } from '@jest/globals';
import * as fs from 'fs';
import * as path from 'path';
import { installSkillEvaluator } from '../src/skillEvaluatorInstall';

// Mock exec function used inside skillEvaluatorInstall
jest.mock('../src/skillEvaluatorInstall', () => {
  const original = jest.requireActual('../src/skillEvaluatorInstall');
  return {
    ...original,
    execCommand: jest.fn(),
  };
});

const { execCommand } = require('../src/skillEvaluatorInstall');

// Helper to reset mocks before each test
beforeEach(() => {
  jest.clearAllMocks();
});

// Mock filesystem structure for Alpine directories
const mockRoot = '/tmp/alpine-mock';
const requiredDirs = [
  'etc',
  'usr/bin',
  'var/lib',
];

function createMockFs() {
  // Ensure clean state
  if (fs.existsSync(mockRoot)) {
    fs.rmSync(mockRoot, { recursive: true, force: true });
  }
  fs.mkdirSync(mockRoot, { recursive: true });
  requiredDirs.forEach((d) => {
    fs.mkdirSync(path.join(mockRoot, d), { recursive: true });
  });
}

describe('installSkillEvaluator', () => {
  test('successful installation when all directories exist and packages install', async () => {
    createMockFs();
    // Mock exec to resolve successfully for each command
    (execCommand as jest.Mock).mockResolvedValue({ stdout: 'ok', stderr: '' });

    const result = await installSkillEvaluator({
      rootPath: mockRoot,
      retryAttempts: 0,
    });

    expect(result.success).toBe(true);
    expect(execCommand).toHaveBeenCalledTimes(2); // apk update + apk add
    expect(execCommand).toHaveBeenCalledWith('apk', ['update'], { cwd: mockRoot });
    expect(execCommand).toHaveBeenCalledWith('apk', ['add', '--no-cache', 'skill-evaluator'], { cwd: mockRoot });
  });

  test('fails when a required directory is missing', async () => {
    createMockFs();
    // Remove one required directory to simulate missing path
    fs.rmSync(path.join(mockRoot, 'usr/bin'), { recursive: true, force: true });

    const result = await installSkillEvaluator({
      rootPath: mockRoot,
      retryAttempts: 0,
    });

    expect(result.success).toBe(false);
    expect(result.error).toMatch(/missing required directory/);
    expect(execCommand).not.toHaveBeenCalled();
  });

  test('retries on package install failure when retryAttempts > 0', async () => {
    createMockFs();
    // First call fails, second succeeds
    (execCommand as jest.Mock)
      .mockRejectedValueOnce(new Error('apk add failed'))
      .mockResolvedValueOnce({ stdout: 'ok', stderr: '' });

    const result = await installSkillEvaluator({
      rootPath: mockRoot,
      retryAttempts: 1,
    });

    expect(result.success).toBe(true);
    expect(execCommand).toHaveBeenCalledTimes(3); // update + first add (fail) + second add (success)
  });

  test('gives up after exhausting retries', async () => {
    createMockFs();
    (execCommand as jest.Mock).mockRejectedValue(new Error('apk add failed'));

    const result = await installSkillEvaluator({
      rootPath: mockRoot,
      retryAttempts: 2,
    });

    expect(result.success).toBe(false);
    expect(result.error).toMatch(/apk add failed/);
    // update + three attempts of add (initial + 2 retries)
    expect(execCommand).toHaveBeenCalledTimes(4);
  });
});
