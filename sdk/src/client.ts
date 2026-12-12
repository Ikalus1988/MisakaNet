// SPDX-License-Identifier: MIT
import { ethers } from "ethers";
import { NON_REENTRANT } from "./security";

export class SicClient {
  private provider: ethers.providers.JsonRpcProvider;
  private signer: ethers.Signer;
  private escrowAddress: string;

  constructor(provider: ethers.providers.JsonRpcProvider, signer: ethers.Signer, escrowAddress: string) {
    this.provider = provider;
    this.signer = signer;
    this.escrowAddress = escrowAddress;
  }

  // Helper to validate task IDs and result strings
  private static validateTaskId(taskId: number) {
    if (!Number.isInteger(taskId) || taskId <= 0) {
      throw new Error("Invalid taskId: must be a positive integer");
    }
  }

  private static validateResult(result: string) {
    if (typeof result !== "string" || result.length === 0) {
      throw new Error("Result cannot be empty");
    }
    if (result.length > 10_000) {
      throw new Error("Result exceeds maximum allowed length");
    }
  }

  @NON_REENTRANT
  async submitTask(taskId: number, result: string): Promise<ethers.providers.TransactionResponse> {
    SicClient.validateTaskId(taskId);
    SicClient.validateResult(result);

    const escrow = new ethers.Contract(this.escrowAddress, [
      "function submitTask(uint256 taskId, bytes calldata result) external"
    ], this.signer);

    // Encode result as bytes and submit
    const tx = await escrow.submitTask(taskId, ethers.utils.toUtf8Bytes(result));
    return tx;
  }
}
