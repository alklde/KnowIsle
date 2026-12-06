import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { EmptyState } from "./EmptyState";

describe("EmptyState", () => {
  it("renders title and description", () => {
    render(<EmptyState title="暂无内容" description="先上传一份文档" />);
    expect(screen.getByText("暂无内容")).toBeInTheDocument();
    expect(screen.getByText("先上传一份文档")).toBeInTheDocument();
  });
});
