"use client";

import { useEffect, useRef } from "react";
import cytoscape, { type Core, type ElementDefinition } from "cytoscape";

import {
  EDGE_LABELS,
  NODE_LABELS,
  type GraphEdge,
  type GraphNode,
} from "./types";

const NODE_SHAPES: Record<GraphNode["node_type"], cytoscape.Css.NodeShape> = {
  ai_agent: "round-rectangle",
  tool: "hexagon",
  service: "rectangle",
  session: "ellipse",
  resource: "diamond",
  security_event: "triangle",
  policy: "pentagon",
};
const NODE_COLORS: Record<GraphNode["node_type"], string> = {
  ai_agent: "#55b4d8",
  tool: "#77c5a7",
  service: "#a69be6",
  session: "#e0b55c",
  resource: "#d98e9b",
  security_event: "#e27678",
  policy: "#96a8bb",
};

export function GraphCanvas({
  nodes,
  edges,
  layout,
  selectedElementId,
  onSelect,
  onReady,
}: {
  nodes: readonly GraphNode[];
  edges: readonly GraphEdge[];
  layout: "cose" | "circle" | "grid" | "breadthfirst" | "concentric";
  selectedElementId?: string;
  onSelect(id?: string): void;
  onReady(cy: Core | null): void;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const instanceRef = useRef<Core | null>(null);
  const selectedIdRef = useRef(selectedElementId);
  const callbacks = useRef({ onSelect, onReady });
  callbacks.current = { onSelect, onReady };
  selectedIdRef.current = selectedElementId;

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const elements: ElementDefinition[] = [
      ...nodes.map((node) => ({
        data: {
          id: node.node_id,
          label: `${NODE_LABELS[node.node_type]} ${node.node_id.split(":").at(-1) ?? node.node_id}`,
        },
        classes: node.node_type,
      })),
      ...edges.map((edge) => ({
        data: {
          id: edge.edge_id,
          source: edge.source_id,
          target: edge.target_id,
          label: EDGE_LABELS[edge.edge_type],
        },
      })),
    ];
    const css = getComputedStyle(container);
    const stylesheet: cytoscape.StylesheetJson = [
      {
        selector: "node",
        style: {
          "background-color": "#55b4d8",
          shape: "round-rectangle",
          label: "data(label)",
          color: css.getPropertyValue("--text").trim() || "#eef4fa",
          "font-family": "ui-monospace, monospace",
          "font-size": 8,
          "font-weight": 500,
          "text-wrap": "ellipsis",
          "text-max-width": "90px",
          "text-valign": "bottom",
          "text-margin-y": 7,
          width: 25,
          height: 25,
          "border-width": 1,
          "border-color": "#152030",
          "overlay-opacity": 0,
          "min-zoomed-font-size": 7,
        },
      },
      ...Object.entries(NODE_SHAPES).map(([type, shape]) => ({
        selector: `node.${type}`,
        style: {
          shape,
          "background-color": NODE_COLORS[type as GraphNode["node_type"]],
        },
      })),
      {
        selector: "edge",
        style: {
          width: 1,
          "line-color": "#52657a",
          "target-arrow-color": "#71849b",
          "target-arrow-shape": "triangle",
          "arrow-scale": 0.72,
          "curve-style": "bezier",
          opacity: 0.55,
          "overlay-opacity": 0,
        },
      },
      {
        selector: "node:selected",
        style: {
          "border-width": 3,
          "border-color": css.getPropertyValue("--accent").trim() || "#38bdf8",
          "underlay-color":
            css.getPropertyValue("--accent").trim() || "#38bdf8",
          "underlay-opacity": 0.12,
          "underlay-padding": 8,
        },
      },
      {
        selector: "edge:selected",
        style: {
          width: 3,
          opacity: 1,
          "line-color": css.getPropertyValue("--accent").trim() || "#38bdf8",
          "target-arrow-color":
            css.getPropertyValue("--accent").trim() || "#38bdf8",
        },
      },
    ];
    const instance = cytoscape({
      container,
      elements,
      minZoom: 0.18,
      maxZoom: 3.4,
      pixelRatio: 1,
      hideEdgesOnViewport: true,
      textureOnViewport: true,
      motionBlur: false,
      style: stylesheet,
      layout: {
        name: layout,
        fit: true,
        padding: 38,
        animate: false,
        randomize: false,
        nodeDimensionsIncludeLabels: true,
        spacingFactor: 1.16,
        avoidOverlap: true,
        roots: undefined,
      },
    });
    instanceRef.current = instance;
    if (selectedIdRef.current)
      instance.getElementById(selectedIdRef.current).select();
    const resizeObserver = new ResizeObserver(() => instance.resize());
    resizeObserver.observe(container);
    instance.on("tap", "node, edge", (event) =>
      callbacks.current.onSelect(event.target.id()),
    );
    instance.on("tap", (event) => {
      if (event.target === instance) callbacks.current.onSelect(undefined);
    });
    callbacks.current.onReady(instance);

    return () => {
      resizeObserver.disconnect();
      instance.destroy();
      instanceRef.current = null;
      callbacks.current.onReady(null);
    };
  }, [nodes, edges, layout]);

  useEffect(() => {
    const cy = instanceRef.current;
    if (!cy) return;
    cy.elements().unselect();
    if (selectedElementId) cy.getElementById(selectedElementId).select();
  }, [selectedElementId]);

  return (
    <div
      ref={containerRef}
      className="gi-canvas"
      role="img"
      aria-label="Interactive synthetic enterprise graph visualization. Use the accessible graph data tables below to inspect and select nodes and relationships."
    />
  );
}
