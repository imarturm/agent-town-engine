#!/usr/bin/env node
// Starts the Python package of the same name and version with uv. It installs nothing by itself and changes no argument.
"use strict";
const { spawn } = require("node:child_process");
const { basename } = require("node:path");
const { name, version } = require("./package.json");

const typed = process.env.npm_command === "exec" ? `npx ${name}` : basename(process.argv[1], ".js");
const engine = spawn("uvx", [`${name}@${version}`, ...process.argv.slice(2)], { stdio: "inherit", env: { ...process.env, MODEL_EXPERIMENTS_COMMAND: typed } });

process.on("SIGINT", () => {});                       // Ctrl+C reaches the engine too, which stops in order and says how to go on
process.on("SIGTERM", () => engine.kill("SIGTERM"));
engine.on("error", (e) => {
  console.error(e.code === "ENOENT" ? "This needs uv, a free tool that brings the right Python along: install it as https://docs.astral.sh/uv/ says, then run the same command again." : `uvx could not be started: ${e.message}`);
  process.exitCode = 1;
});
engine.on("exit", (code, signal) => { process.exitCode = code ?? (signal === "SIGINT" ? 130 : 1); });
