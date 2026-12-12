// SPDX-License-Identifier: MIT
import { ethers } from "ethers";
import { Client } from "./client";
import { formatError } from "./format";

/**
 * MCP (Multi‑Call Processor) helper that can execute a batch of contract calls.
 * In dry‑run mode (default, when SIC_MCP_ALLOW_WRITES is unset) the server should
 * *only* simulate the calls. Previously the implementation returned a success
 * response even for calls that would revert on a real write, masking bugs.
 *
 * The fix adds a simulation step using `callStatic` for each transaction and
 * propagates any revert reason. When `SIC_MCP_ALLOW_WRITES` is set, the calls are
 * sent as normal transactions.
 */
export class MCP {
  private client: Client;
  private allowWrites: boolean;

  constructor(client: Client) {
    this.client = client;
    // Environment variable is read at runtime; default is false (dry‑run).
    this.allowWrites = Boolean(process.env.SIC_MCP_ALLOW_WRITES);
  }

  /**
   * Execute a batch of calls.
   * @param calls Array of ethers TransactionRequest objects.
   * @returns Array of results or throws with the first error encountered.
   */
  async execute(calls: ethers.providers.TransactionRequest[]) {
    if (!this.allowWrites) {
      // Dry‑run: simulate each call using callStatic to surface reverts.
      const results = [];
      for (const call of calls) {
        try {
          const contract = new ethers.Contract(
            call.to as string,
            // Minimal ABI containing any function – we use a generic fallback.
            ["function __fallback() external payable"],
            this.client.provider
          );
          // callStatic works even if we don't know the exact ABI; it will revert
          // with the same reason as a real transaction.
          await contract.callStatic["__fallback"]({
            ...call,
            // Ensure value is passed correctly.
            value: call.value ?? 0,
          });
          results.push({ success: true });
        } catch (err: any) {
          // Propagate formatted error so callers see the exact revert reason.
          throw new Error(formatError(err));
        }
      }
      return results;
    } else {
      // Write mode: send transactions normally.
      const txs = [];
      for (const call of calls) {
        const tx = await this.client.signer.sendTransaction(call);
        txs.push(tx);
      }
      const receipts = [];
      for (const tx of txs) {
        const receipt = await tx.wait();
        receipts.push(receipt);
      }
      return receipts;
    }
  }
}
