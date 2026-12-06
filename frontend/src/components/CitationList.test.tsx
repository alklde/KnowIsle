import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CitationList } from "./CitationList";

describe("CitationList", () => {
  it("renders citation titles and source numbers", () => {
    render(
      <CitationList
        citations={[
          {
            source_id: 1,
            document_id: "doc-1",
            title: "产品手册",
            chunk_index: 0,
            score: 0.91,
          },
        ]}
      />,
    );
    expect(screen.getByText("产品手册")).toBeInTheDocument();
    expect(screen.getByText("1")).toBeInTheDocument();
  });
});
