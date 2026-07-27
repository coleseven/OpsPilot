import path from "node:path";
import { emitStandaloneOutput } from "../node_modules/vinext/dist/build/standalone.js";

const root = process.cwd();
const result = emitStandaloneOutput({
  root,
  outDir: path.join(root, "dist"),
});

console.log(
  `[container] Standalone frontend emitted with ${result.copiedPackages.length} runtime packages.`,
);
