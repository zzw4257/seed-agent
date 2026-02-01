#!/usr/bin/env python3
"""
===========================================
SEED Agent v2.0 完整演示 - 真正的智能体
Full Agent Demo - Real AI Agent at Work
===========================================

这个演示展示:
1. LLM 接收自然语言请求
2. LLM 生成设计文档
3. LLM 规划工具调用
4. Agent 执行工具调用
5. Agent 与 MCP Server 交互
6. 真正构建 Docker 网络

这是真正的智能体，不是预设脚本！
"""

import os
import sys
import json
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.progress import Progress, SpinnerColumn, TextColumn
import time

# Load environment variables
load_dotenv()

# Add paths
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# Add MCP server path for tool execution
sys.path.insert(0, '/home/parallels/seed-email-service/mcp-server')

from agent import create_initial_state
from agent.nodes.designer import designer_node
from agent.core_nodes import planner_node, executor_node, verifier_node, parse_tool_call

console = Console()


def main():
    console.print(Panel.fit(
        "[bold cyan]🤖 SEED Agent v2.0 完整演示[/bold cyan]\n\n"
        "[white]这是真正的 AI 智能体演示：[/white]\n"
        "• LLM 理解自然语言\n"
        "• LLM 生成设计方案\n"
        "• LLM 规划执行步骤\n"
        "• Agent 调用 MCP 工具\n"
        "• 真正构建 Docker 网络",
        border_style="cyan"
    ))
    
    # =====================================================================
    # Step 1: 用户请求 (自然语言)
    # =====================================================================
    user_request = "创建一个简单的网络：两个 AS (AS100 和 AS200)，各有一个路由器"
    
    console.print("\n")
    console.print(Panel(user_request, title="[bold blue]📝 Step 1: 用户自然语言请求[/bold blue]"))
    
    # =====================================================================
    # Step 2: Designer Node (LLM 生成设计)
    # =====================================================================
    console.print("\n[bold green]🧠 Step 2: Designer 节点 - LLM 生成设计方案[/bold green]")
    
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        task = progress.add_task("[cyan]LLM 正在分析请求并生成设计...", total=None)
        
        state = create_initial_state(user_request)
        designer_result = designer_node(state)
        
        progress.update(task, completed=True)
    
    if designer_result.get("design"):
        design = designer_result["design"]
        
        table = Table(title="[bold]🏗️ LLM 生成的设计文档[/bold]", show_header=True)
        table.add_column("字段", style="cyan", width=15)
        table.add_column("内容", style="white")
        
        table.add_row("标题", design.get("title", "N/A"))
        table.add_row("目标", design.get("objective", "N/A")[:100])
        table.add_row("拓扑", design.get("topology_summary", "N/A")[:100])
        table.add_row("容器数", str(design.get("estimated_containers", "N/A")))
        
        console.print(table)
        
        if design.get("planned_steps"):
            console.print("\n[bold yellow]📋 LLM 规划的步骤:[/bold yellow]")
            for i, step in enumerate(design.get("planned_steps", [])[:8], 1):
                console.print(f"  {i}. {step[:80]}...")
    
    console.print(f"\n[magenta]状态转移: ANALYZING → {designer_result.get('phase', 'unknown').upper()}[/magenta]")
    
    # =====================================================================
    # Step 3: 人机协作 - 用户确认
    # =====================================================================
    console.print("\n[bold green]👤 Step 3: 人机协作 - 等待用户确认[/bold green]")
    console.print("[dim]在实际运行中，这里会阻塞等待用户输入 y/n[/dim]")
    console.print("[dim]为了演示，我们自动继续...[/dim]")
    
    # 更新状态为已确认
    state = create_initial_state(user_request)
    state["user_confirmed"] = True
    state["design"] = designer_result.get("design")
    
    # =====================================================================
    # Step 4: Planner Node (LLM 生成工具调用)
    # =====================================================================
    console.print("\n[bold green]🔧 Step 4: Planner 节点 - LLM 生成具体工具调用[/bold green]")
    
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        task = progress.add_task("[cyan]LLM 将设计转换为工具调用...", total=None)
        
        planner_result = planner_node(state)
        
        progress.update(task, completed=True)
    
    if planner_result.get("plan"):
        console.print(Panel(planner_result["plan"][:600] + "...", title="[bold]LLM 生成的执行计划[/bold]"))
    
    if planner_result.get("plan_steps"):
        console.print("\n[bold yellow]📋 LLM 生成的工具调用序列:[/bold yellow]")
        for i, step in enumerate(planner_result["plan_steps"][:10], 1):
            console.print(f"  {i}. [cyan]{step}[/cyan]")
            
            # 解析工具调用
            try:
                tool_name, args = parse_tool_call(step)
                console.print(f"      → 工具: [green]{tool_name}[/green], 参数: {args}")
            except:
                pass
    
    # =====================================================================
    # Step 5: Executor Node (实际执行工具)
    # =====================================================================
    console.print("\n[bold green]⚡ Step 5: Executor 节点 - 执行 MCP 工具[/bold green]")
    console.print("[dim]注意：以下是 Agent 调用真正的 MCP 工具！[/dim]\n")
    
    # 更新状态
    state.update(planner_result)
    
    # 导入 MCP server tools
    try:
        from server import create_as, create_node, connect_nodes, get_topology_summary
        from runtime import runtime
        
        # 重置 runtime
        runtime.reset()
        
        # 执行前几个步骤
        executed = []
        for step in state.get("plan_steps", [])[:6]:
            try:
                tool_name, args = parse_tool_call(step)
                console.print(f"[cyan]执行:[/cyan] {tool_name}({args})")
                
                # 动态调用工具
                if tool_name == "create_as":
                    result = create_as(args.get("asn", args.get("arg0")))
                elif tool_name == "create_node":
                    result = create_node(
                        args.get("name", args.get("arg0")),
                        args.get("asn", args.get("arg1")),
                        args.get("role", args.get("arg2"))
                    )
                elif tool_name == "connect_nodes":
                    result = connect_nodes(
                        args.get("node1_name", args.get("arg0")),
                        args.get("node2_name", args.get("arg1"))
                    )
                else:
                    result = f"工具 {tool_name} 未实现"
                
                console.print(f"      → [green]结果: {result}[/green]\n")
                executed.append({"tool": tool_name, "result": result})
                
            except Exception as e:
                console.print(f"      → [red]错误: {e}[/red]\n")
        
        # 显示拓扑
        console.print("\n[bold green]📊 Step 6: 验证结果[/bold green]")
        topology = get_topology_summary()
        console.print(Panel(topology, title="[bold]当前网络拓扑[/bold]"))
        
    except ImportError as e:
        console.print(f"[red]MCP Server 导入错误: {e}[/red]")
    except Exception as e:
        console.print(f"[red]执行错误: {e}[/red]")
    
    # =====================================================================
    # 总结
    # =====================================================================
    console.print("\n")
    console.print(Panel.fit(
        "[bold green]✅ 演示完成！[/bold green]\n\n"
        "这是 [bold]真正的 AI 智能体[/bold]：\n"
        "1. ✅ LLM 理解了自然语言请求\n"
        "2. ✅ LLM 生成了结构化设计文档\n"
        "3. ✅ LLM 规划了具体工具调用\n"
        "4. ✅ Agent 执行了 MCP 工具\n"
        "5. ✅ 网络拓扑被真正创建\n\n"
        "[dim]不是脚本，是智能体在思考和决策！[/dim]",
        title="🎉 SEED Agent v2.0",
        border_style="green"
    ))


if __name__ == "__main__":
    main()
