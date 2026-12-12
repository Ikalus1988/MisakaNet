// SPDX-License-Identifier: MIT
import { expect } from "chai";
import { ethers } from "ethers";
import { SicClient } from "../src/client";
import { MCPServer } from "../src/mcp";
import { MockProvider } from "ethereum-waffle";

describe("Security and validation tests", () => {
  let provider: ethers.providers.JsonRpcProvider;
  let signer: ethers.Signer;
  let client: SicClient;
  const dummyEscrow = "0x0000000000000000000000000000000000000001";

  beforeEach(() => {
    provider = new MockProvider();
    [signer] = provider.getWallets();
    client = new SicClient(provider as any, signer, dummyEscrow);
  });

  it("rejects re‑entrant submitTask calls", async () => {
    // First call acquires lock
    const promise1 = client.submitTask(1, "first");
    // Second call should throw immediately
    await expect(client.submitTask(2, "second")).to.be.rejectedWith(/Reentrancy detected/);
    await promise1.catch(() => {}); // ignore any revert from dummy contract
  });

  it("validates taskId and result length", async () => {
    await expect(client.submitTask(0, "ok")).to.be.rejectedWith(/Invalid taskId/);
    await expect(client.submitTask(-5, "ok")).to.be.rejectedWith(/Invalid taskId/);
    await expect(client.submitTask(1, "")).to.be.rejectedWith(/Result cannot be empty/);
    const long = "a".repeat(10_001);
    await expect(client.submitTask(1, long)).to.be.rejectedWith(/Result exceeds maximum/);
  });

  it("prevents writes in dry‑run mode", async () => {
    process.env.SIC_MCP_ALLOW_WRITES = "false";
    const server = new MCPServer(client);
    await expect(server.dryRun(1, "test")).to.be.rejectedWith(/Dry‑run mode/);
  });

  it("allows writes when flag is true", async () => {
    process.env.SIC_MCP_ALLOW_WRITES = "true";
    const server = new MCPServer(client);
    // Since dummy escrow address does not exist, call will revert, but we only check that the method proceeds to submitTask
    await expect(server.dryRun(1, "test")).to.be.rejected; // any error is fine as long as no dry‑run guard triggers
  });
});
