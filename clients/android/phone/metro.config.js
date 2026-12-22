// metro.config.js — the phone bundles the shared Jinx package and its offline assets.
const path = require("path");
const { getDefaultConfig } = require("expo/metro-config");

const config = getDefaultConfig(__dirname);

// The Jinx package is a sibling in the workspace; watch it so ../jinx imports bundle.
config.watchFolders = [path.resolve(__dirname, "..")];

["glb", "gltf", "bin", "mp4"].forEach((ext) => {
  if (!config.resolver.assetExts.includes(ext)) config.resolver.assetExts.push(ext);
});

module.exports = config;
