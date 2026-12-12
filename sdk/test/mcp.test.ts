import { expect } from "chai";
import { ethers } from "ethers";
import { MockProvider } from "@ethereum-waffle/provider";
import { Client } from "../src/client";
import { MCP } from "../src/mcp";
import { MockUSDC } from "../src/__mocks__/MockUSDC"; // we will create a simple mock contract

/**
 * Helper to deploy a contract that always reverts on a specific function.
 */
async function deployRevertingContract(provider: ethers.providers.Provider, signer: ethers.Signer) {
  const factory = new ethers.ContractFactory(
    [
      "function willRevert() external",
      "function willSucceed() external returns (uint256)"
    ],
    // Simple bytecode that reverts on willRevert and returns 1 on willSucceed.
    "0x608060405234801561001057600080fd5b5061010c806100206000396000f3fe6080604052600436106100295760003560e01c806327e235e31461002e578063c605e2b01461004a575b600080fd5b610036610064565b60405161004391906100b6565b60405180910390f35b61005261006a565b60405161005f91906100b6565b60405180910390f35b6000602081905550600054600160a060020a031681565b600080fd5b600081905091905056fea2646970667358221220b5c5c0c5c2c5c5c5c5c5c5c5c5c5c5c5c5c5c5c5c5c5c5c5c5c5c5c5c5c5c5c64736f6c634300080a0033",
    signer
  );
  const contract = await factory.deploy();
  await contract.deployed();
  return contract;
}

describe("MCP dry‑run mode validation", function () {
  let provider: ethers.providers.Provider;
  let signer: ethers.Signer;
  let client: Client;
  let mcp: MCP;

  beforeEach(async function () {
    provider = new MockProvider();
    [signer] = provider.getWallets();
    client = new Client({ provider, signer });
    // Ensure dry‑run mode (no env var).
    delete process.env.SIC_MCP_ALLOW_WRITES;
    mcp = new MCP(client);
  });

  it("should reject a call that would revert when simulated", async function () {
    const badContract = await deployRevertingContract(provider, signer);
    const call = {
      to: badContract.address,
      data: badContract.interface.encodeFunctionData("willRevert"),
    } as ethers.providers.TransactionRequest;

    await expect(mcp.execute([call])).to.be.rejectedWith(/revert/);
  });

  it("should succeed for calls that do not revert", async function () {
    const goodContract = await deployRevertingContract(provider, signer);
    const call = {
      to: goodContract.address,
      data: goodContract.interface.encodeFunctionData("willSucceed"),
    } as ethers.providers.TransactionRequest;

    const result = await mcp.execute([call]);
    expect(result).to.be.an("array").with.lengthOf(1);
    expect(result[0]).to.have.property("success", true);
  });
});
