// metro.config.js — Enables offline bundling of .glb/.gltf/.bin/.mp4 assets (AVT-101)
const { getDefaultConfig } = require('expo/metro-config');

const config = getDefaultConfig(__dirname);

['glb', 'gltf', 'bin', 'mp4'].forEach((ext) => {
  if (!config.resolver.assetExts.includes(ext)) {
    config.resolver.assetExts.push(ext);
  }
});

module.exports = config;
