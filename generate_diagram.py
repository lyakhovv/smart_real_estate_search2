#!/usr/bin/env python3
"""Generate Smart Real Estate Search architecture diagram in .drawio format."""
import os
import urllib.parse

ICONS_PATH = os.path.expanduser("~/.kiro/data/AWS_all_icons")


def load_icon(icon_name):
    icon_path = f"{ICONS_PATH}/{icon_name}.svg"
    if os.path.exists(icon_path):
        with open(icon_path, 'r', encoding='utf-8') as f:
            return urllib.parse.quote(f.read())
    print(f"Warning: {icon_name} not found")
    return None


def create_icon_cell(icon_name, x, y, width=60, height=60, label="", cell_id=None):
    icon_encoded = load_icon(icon_name)
    if not icon_encoded:
        return ""
    if not cell_id:
        cell_id = icon_name.replace('_', '-').replace('Arch_', '').replace('Res_', '').replace('.', '-')
    label_escaped = (label.replace('&', '&amp;').replace('<', '&lt;')
                          .replace('>', '&gt;').replace('"', '&quot;').replace('\n', '&#10;'))
    return f'''<mxCell id="{cell_id}" value="{label_escaped}" style="shape=image;verticalLabelPosition=bottom;labelBackgroundColor=default;verticalAlign=top;aspect=fixed;imageAspect=0;image=data:image/svg+xml,{icon_encoded};fontStyle=1;fontSize=11;" vertex="1" parent="1">
          <mxGeometry x="{x}" y="{y}" width="{width}" height="{height}" as="geometry"/>
        </mxCell>'''


def create_arrow(source_id, target_id, label="", arrow_id=None, color="#232F3E", dashed=0):
    if not arrow_id:
        arrow_id = f"arrow-{source_id}-{target_id}".replace('.', '-')
    label_escaped = (label.replace('&', '&amp;').replace('<', '&lt;')
                          .replace('>', '&gt;').replace('"', '&quot;'))
    dash_style = "dashed=1;" if dashed else ""
    return f'''<mxCell id="{arrow_id}" value="{label_escaped}" style="edgeStyle=orthogonalEdgeStyle;rounded=1;orthogonalLoop=1;jettySize=auto;html=1;strokeWidth=2;strokeColor={color};fontSize=10;fontStyle=1;{dash_style}" edge="1" parent="1" source="{source_id}" target="{target_id}">
          <mxGeometry relative="1" as="geometry"/>
        </mxCell>'''


def create_group(x, y, width, height, label, color="#8C4FFF", fill="none", group_id=None, font_size=12, dashed=0):
    if not group_id:
        group_id = label.replace(' ', '-').replace('(', '').replace(')', '').replace('.', '-').lower()
    dash_style = "dashed=1;" if dashed else "dashed=0;"
    return f'''<mxCell id="{group_id}" value="{label}" style="points=[[0,0],[0.25,0],[0.5,0],[0.75,0],[1,0],[1,0.25],[1,0.5],[1,0.75],[1,1],[0.75,1],[0.5,1],[0.25,1],[0,1],[0,0.75],[0,0.5],[0,0.25]];outlineConnect=0;gradientColor=none;html=1;whiteSpace=wrap;fontSize={font_size};fontStyle=1;container=1;pointerEvents=0;collapsible=0;recursiveResize=0;shape=mxgraph.aws4.group;strokeColor={color};fillColor={fill};verticalAlign=top;align=left;spacingLeft=30;fontColor={color};{dash_style}strokeWidth=2;" vertex="1" parent="1">
          <mxGeometry x="{x}" y="{y}" width="{width}" height="{height}" as="geometry"/>
        </mxCell>'''


def create_text(x, y, width, height, text, cell_id, font_size=11, font_color="#333333", bold=False):
    style = "fontStyle=1;" if bold else ""
    text_escaped = (text.replace('&', '&amp;').replace('<', '&lt;')
                        .replace('>', '&gt;').replace('"', '&quot;').replace('\n', '&#10;'))
    return f'''<mxCell id="{cell_id}" value="{text_escaped}" style="text;html=1;align=left;verticalAlign=top;resizable=0;points=[];autosize=1;strokeColor=none;fillColor=none;fontSize={font_size};fontColor={font_color};{style}" vertex="1" parent="1">
          <mxGeometry x="{x}" y="{y}" width="{width}" height="{height}" as="geometry"/>
        </mxCell>'''


def generate_diagram(cells, arrows, groups=[]):
    content = '\n        '.join(groups + cells + arrows)
    return f'''<mxfile host="app.diagrams.net">
  <diagram name="Smart Real Estate Search Architecture" id="smart-re-arch">
    <mxGraphModel dx="1400" dy="900" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="1400" pageHeight="900">
      <root>
        <mxCell id="0"/>
        <mxCell id="1" parent="0"/>
        {content}
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>'''


if __name__ == "__main__":
    # ── Groups ──
    groups = [
        # Title
        create_text(380, 10, 640, 30, "Smart Real Estate Search — AWS Architecture", "title", font_size=18, font_color="#232F3E", bold=True),

        # External / User zone
        create_group(30, 60, 200, 130, "End Users", color="#666666", fill="#E8E8E8", group_id="grp-users", dashed=1),

        # AWS Account boundary
        create_group(270, 50, 1100, 790, "AWS Account (us-east-1)", color="#FF9900", fill="#FFF8EF", group_id="grp-aws", font_size=14),

        # Presentation tier
        create_group(300, 100, 500, 130, "Presentation Tier", color="#8C4FFF", fill="#F3EDFF", group_id="grp-presentation"),

        # Agent Orchestration tier
        create_group(300, 270, 740, 150, "Agent Orchestration Tier", color="#ED7100", fill="#FFF3E6", group_id="grp-orchestration"),

        # Data &amp; AI tier
        create_group(300, 460, 740, 150, "Storage &amp; AI Tier", color="#248814", fill="#E9F3E6", group_id="grp-data"),

        # MCP Tool Layer
        create_group(300, 650, 740, 150, "MCP Tool Layer (FastMCP Server)", color="#4ECDC4", fill="#E6FAF8", group_id="grp-mcp"),

        # Supporting services
        create_group(1080, 270, 260, 340, "Supporting Services", color="#DD344C", fill="#FDE8EC", group_id="grp-support"),
    ]

    # ── Cells ──
    cells = [
        # Users
        create_icon_cell("Res_User_48_Light", 100, 90, 50, 50, "Users", cell_id="user"),

        # Presentation tier
        create_icon_cell("Arch_Amazon-CloudFront_64", 330, 130, 60, 60, "CloudFront&#10;(CDN + OAC)", cell_id="cloudfront"),
        create_icon_cell("Res_Amazon-Simple-Storage-Service_Bucket_48", 480, 135, 50, 50, "S3 Bucket&#10;(Static Site)", cell_id="s3-website"),
        create_icon_cell("Arch_Amazon-API-Gateway_64", 640, 130, 60, 60, "API Gateway&#10;(REST)", cell_id="apigw"),

        # Orchestration tier
        create_icon_cell("Arch_AWS-Lambda_64", 330, 300, 60, 60, "Proxy Lambda&#10;(agent_proxy.py)", cell_id="proxy-lambda"),
        create_icon_cell("Arch_Amazon-Bedrock_64", 560, 300, 60, 60, "Bedrock Agent&#10;(Nova Pro)", cell_id="bedrock-agent"),
        create_icon_cell("Arch_AWS-Lambda_64", 790, 300, 60, 60, "Action Lambda&#10;(agent_handler.py)", cell_id="action-lambda"),

        # Data & AI tier
        create_icon_cell("Res_Amazon-Simple-Storage-Service_S3-Vectors_48", 330, 495, 50, 50, "S3 Vectors&#10;(1024-dim)", cell_id="s3-vectors"),
        create_icon_cell("Arch_Amazon-Bedrock_64", 560, 490, 60, 60, "Titan Embeddings&#10;v2", cell_id="titan-embed"),
        create_icon_cell("Res_Amazon-Simple-Storage-Service_Bucket_48", 790, 500, 50, 50, "S3 Bucket&#10;(Vector Storage)", cell_id="s3-vector-bucket"),

        # MCP Tools
        create_icon_cell("Arch-Category_Front-End-Web-Mobile_64", 330, 680, 50, 50, "Property&#10;Search", cell_id="mcp-property"),
        create_icon_cell("Arch-Category_Front-End-Web-Mobile_64", 440, 680, 50, 50, "Weather&#10;(Open-Meteo)", cell_id="mcp-weather"),
        create_icon_cell("Arch-Category_Front-End-Web-Mobile_64", 550, 680, 50, 50, "Crime&#10;Stats", cell_id="mcp-crime"),
        create_icon_cell("Arch-Category_Front-End-Web-Mobile_64", 660, 680, 50, 50, "Schools &amp;&#10;Walkability", cell_id="mcp-schools"),
        create_icon_cell("Arch-Category_Front-End-Web-Mobile_64", 770, 680, 50, 50, "Neighborhood&#10;Report", cell_id="mcp-neighborhood"),
        create_icon_cell("Arch_AWS-Partner-Central_64", 900, 680, 50, 50, "Redfin MCP&#10;(External)", cell_id="mcp-redfin"),

        # Supporting services
        create_icon_cell("Arch_AWS-Identity-and-Access-Management_64", 1130, 300, 60, 60, "IAM&#10;(Roles &amp; Policies)", cell_id="iam"),
        create_icon_cell("Arch_Amazon-CloudWatch_64", 1250, 300, 60, 60, "CloudWatch&#10;(Logs)", cell_id="cloudwatch"),
        create_icon_cell("Arch_AWS-Cloud-Development-Kit_64", 1130, 440, 60, 60, "AWS CDK&#10;(IaC)", cell_id="cdk"),
        create_icon_cell("Arch_AWS-CloudFormation_64", 1250, 440, 60, 60, "CloudFormation&#10;(Stacks)", cell_id="cfn"),
    ]

    # ── Arrows ──
    arrows = [
        # User → CloudFront
        create_arrow("user", "cloudfront", "HTTPS", color="#FF6B6B"),
        # CloudFront → S3 Website
        create_arrow("cloudfront", "s3-website", "OAC", color="#FF6B6B"),
        # User → API Gateway (via frontend JS)
        create_arrow("user", "apigw", "POST /agent", color="#4ECDC4"),
        # API Gateway → Proxy Lambda
        create_arrow("apigw", "proxy-lambda", "Invoke", color="#4ECDC4"),
        # Proxy Lambda → Bedrock Agent
        create_arrow("proxy-lambda", "bedrock-agent", "InvokeAgent", color="#AA96DA"),
        # Bedrock Agent → Action Lambda
        create_arrow("bedrock-agent", "action-lambda", "Action Group", color="#AA96DA"),
        # Action Lambda → S3 Vectors
        create_arrow("action-lambda", "s3-vectors", "Cosine Search", color="#6BCB77"),
        # Action Lambda → Titan Embeddings
        create_arrow("action-lambda", "titan-embed", "Generate&#10;Embeddings", color="#6BCB77"),
        # Action Lambda → S3 Vector Bucket
        create_arrow("action-lambda", "s3-vector-bucket", "Read Vectors", color="#6BCB77"),
        # Titan → S3 Vectors (embeddings stored)
        create_arrow("titan-embed", "s3-vectors", "1024-dim", color="#95E1D3", dashed=1),
        # CDK → CFN
        create_arrow("cdk", "cfn", "Synth", color="#DD344C"),
    ]

    # ── Legend ──
    legend = create_group(30, 680, 240, 150, "Legend", color="#666666", fill="#FFFFFF", group_id="grp-legend")
    legend_items = [
        create_text(40, 710, 220, 25, "🔴 User → Static Content Flow", "leg1", font_size=10),
        create_text(40, 730, 220, 25, "🟢 Agent Query Flow", "leg2", font_size=10),
        create_text(40, 750, 220, 25, "🟣 Bedrock Orchestration", "leg3", font_size=10),
        create_text(40, 770, 220, 25, "🟢 Data &amp; Embedding Flow", "leg4", font_size=10),
        create_text(40, 790, 220, 25, "17 properties | 8 MCP tools | 2 CDK stacks", "leg5", font_size=9, font_color="#888888"),
    ]

    groups.append(legend)
    cells.extend(legend_items)

    output_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "architecture.drawio")
    with open(output_path, "w") as f:
        f.write(generate_diagram(cells, arrows, groups))
    print(f"Generated {output_path}")
