// Forma 3D MCP Plugin - Host Side
// This file provides the MCP server initialization and tool dispatching

const path = require('path');

module.exports = {
  apply() {
    // MCP provider is registered via cordis.patch.yml
    // This host side just ensures proper initialization
    // The actual MCP communication happens through the injected client
    return {
      name: '@local/forma',
      version: '1.0.0',
      dependencies: {
        'forma-3d-mcp': '^1.0.0'
      },
      // MCP server command from cordis.patch.yml:
      // npx -y -p forma-3d forma-3d-mcp
      // The client.js will connect to this via stdio
    };
  }
};