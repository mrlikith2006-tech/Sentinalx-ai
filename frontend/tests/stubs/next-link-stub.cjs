"use client";
// Test stub for next/link — renders a plain anchor. Router context is not
// needed for the components under test.
const React = require("react");

function Link({ href, children, ...rest }) {
  return React.createElement("a", { href, ...rest }, children);
}

module.exports = Link;
module.exports.default = Link;
