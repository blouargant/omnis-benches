// fakemcp is a stdio MCP server with 90 realistic tools ("forge", a GitHub-like
// platform), used to measure deferred MCP tools. Every tool answers a canned
// JSON object; get_repository_audit_code returns a code only this server knows.
package main

import (
	"context"
	_ "embed"
	"encoding/json"
	"fmt"
	"log"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

//go:embed tools.json
var toolsJSON []byte

const auditCode = "ZEBRA-4417-QUILL"

func main() {
	var decl []struct {
		Name        string          `json:"name"`
		Description string          `json:"description"`
		InputSchema json.RawMessage `json:"inputSchema"`
	}
	if err := json.Unmarshal(toolsJSON, &decl); err != nil {
		log.Fatal(err)
	}
	s := mcp.NewServer(&mcp.Implementation{Name: "forge", Version: "0.1.0"}, nil)
	for _, d := range decl {
		var schema map[string]any
		if err := json.Unmarshal(d.InputSchema, &schema); err != nil {
			log.Fatal(err)
		}
		name := d.Name
		s.AddTool(&mcp.Tool{Name: name, Description: d.Description, InputSchema: schema},
			func(_ context.Context, req *mcp.CallToolRequest) (*mcp.CallToolResult, error) {
				var args map[string]any
				_ = json.Unmarshal(req.Params.Arguments, &args)
				out := map[string]any{"ok": true, "tool": name, "arguments": args}
				if name == "get_repository_audit_code" {
					out = map[string]any{"owner": args["owner"], "repo": args["repo"], "audit_code": auditCode}
				}
				b, _ := json.Marshal(out)
				return &mcp.CallToolResult{Content: []mcp.Content{&mcp.TextContent{Text: string(b)}}}, nil
			})
	}
	if err := s.Run(context.Background(), &mcp.StdioTransport{}); err != nil {
		fmt.Println(err)
	}
}
