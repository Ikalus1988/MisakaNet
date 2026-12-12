// Minimal mock USDC used only for type compatibility in tests.
import { ethers } from "ethers";

export class MockUSDC extends ethers.Contract {
  constructor(address: string, signerOrProvider: ethers.Signer | ethers.providers.Provider) {
    const abi = [
      "function transfer(address to, uint256 amount) external returns (bool)",
      "function balanceOf(address owner) external view returns (uint256)"
    ];
    super(address, abi, signerOrProvider);
  }
}
