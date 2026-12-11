"use client";

export default function GlobalError({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang="en">
      <body
        style={{
          margin: 0,
          minHeight: "100vh",
          background: "#0b1120",
          color: "#f1f5f9",
          fontFamily: "system-ui, sans-serif",
        }}
      >
        <main
          role="alert"
          style={{
            maxWidth: 580,
            margin: "12vh auto",
            padding: 24,
            border: "1px solid #40536e",
            borderRadius: 14,
            background: "#111b2b",
          }}
        >
          <p style={{ color: "#38bdf8", fontSize: 12, letterSpacing: 1 }}>
            SENTINELAI X · APPLICATION
          </p>
          <h1 style={{ fontSize: 26 }}>The application could not start</h1>
          <p style={{ color: "#a4b3c7", lineHeight: 1.6 }}>
            A rendering error interrupted this page. Sensitive error details are
            not displayed.
          </p>
          <button
            type="button"
            onClick={reset}
            style={{
              padding: "10px 14px",
              borderRadius: 8,
              border: "1px solid #40536e",
              background: "#18263a",
              color: "#f1f5f9",
              cursor: "pointer",
            }}
          >
            Retry application
          </button>
        </main>
      </body>
    </html>
  );
}
