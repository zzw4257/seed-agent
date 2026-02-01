#!/usr/bin/env python3
"""
===========================================
SEED Agent 真实演示 - 使用 LLM 智能体
Real Agent Demo with LLM Intelligence
===========================================

这是真正的 Agent 演示：
- 使用 LangGraph 状态机
- LLM (MIMO/GPT) 进行推理和规划
- 动态决策工具调用
- 人机协作工作流

用户只需要用自然语言描述需求，Agent 会：
1. 理解需求
2. 生成设计文档
3. 等待用户确认
4. 执行工具调用
5. 验证结果
"""

import os
import sys
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.live import Live
from rich.layout import Layout
import time

# Load environment variables
load_dotenv()

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent import AgentState, create_initial_state
from agent.graph import create_agent_graph, run_agent_with_auto_confirm
from agent.nodes.designer import designer_node
from agent.nodes.confirmation import format_design_for_user

console = Console()


def demo_designer():
    """Demonstrate the Designer node with LLM reasoning."""
    console.print("\n[bold cyan]═══════════════════════════════════════════════════════[/bold cyan]")
    console.print("[bold cyan]  🤖 SEED Agent v2.0 - 智能设计演示[/bold cyan]")
    console.print("[bold cyan]═══════════════════════════════════════════════════════[/bold cyan]\n")
    
    # User request
    user_request = "创建一个简单的BGP网络：包含3个AS (AS100, AS200, AS300)，通过一个IX互联，每个AS有一个路由器和一个主机"
    
    console.print(Panel(user_request, title="[bold blue]📝 用户请求 (自然语言)[/bold blue]"))
    
    console.print("\n[bold yellow]⏳ Agent 正在思考和规划...[/bold yellow]\n")
    time.sleep(1)
    
    # Create initial state
    state = create_initial_state(user_request)
    
    # Run designer node (this calls the LLM)
    console.print("[dim]调用 LLM 生成设计文档...[/dim]\n")
    
    try:
        result = designer_node(state)
        
        # Show design document
        if result.get("design"):
            design = result["design"]
            
            # Format as table
            table = Table(title="🏗️ Agent 生成的设计文档", show_header=True)
            table.add_column("字段", style="cyan")
            table.add_column("内容", style="white")
            
            table.add_row("标题", design.get("title", "N/A"))
            table.add_row("目标", design.get("objective", "N/A"))
            table.add_row("拓扑", design.get("topology_summary", "N/A"))
            table.add_row("预估容器", str(design.get("estimated_containers", "N/A")))
            
            console.print(table)
            
            # Show planned steps
            console.print("\n[bold green]📋 Agent 规划的执行步骤:[/bold green]")
            for i, step in enumerate(design.get("planned_steps", []), 1):
                console.print(f"  {i}. {step}")
            
            if design.get("risks_or_notes"):
                console.print("\n[bold yellow]⚠️ 风险/注意事项:[/bold yellow]")
                for note in design.get("risks_or_notes", []):
                    console.print(f"  • {note}")
            
            console.print(f"\n[bold magenta]Agent 状态: {result.get('phase', 'unknown')}[/bold magenta]")
            
            return design
        else:
            console.print("[red]设计生成失败[/red]")
            if result.get("error_message"):
                console.print(f"[red]{result['error_message']}[/red]")
                
    except Exception as e:
        console.print(f"[bold red]LLM 调用错误:[/bold red] {e}")
        console.print("\n[yellow]提示: 请确保 .env 文件中配置了正确的 API 密钥[/yellow]")
        raise


def demo_full_agent():
    """Demonstrate the full agent workflow with auto-confirm."""
    console.print("\n[bold cyan]═══════════════════════════════════════════════════════[/bold cyan]")
    console.print("[bold cyan]  🚀 SEED Agent v2.0 - 完整工作流演示 (自动确认模式)[/bold cyan]")
    console.print("[bold cyan]═══════════════════════════════════════════════════════[/bold cyan]\n")
    
    user_request = "创建两个AS: AS100 和 AS200，各有一个路由器"
    
    console.print(Panel(user_request, title="[bold blue]📝 用户请求[/bold blue]"))
    console.print("\n[bold yellow]⏳ Agent 正在执行完整工作流...[/bold yellow]\n")
    
    try:
        final_state = run_agent_with_auto_confirm(user_request)
        
        console.print("\n[bold green]═══ Agent 执行完成 ═══[/bold green]\n")
        
        # Show results
        if final_state.get("plan"):
            console.print(Panel(final_state["plan"][:500], title="[bold]生成的执行计划[/bold]"))
        
        if final_state.get("tool_calls"):
            console.print("\n[bold yellow]工具调用记录:[/bold yellow]")
            for i, tc in enumerate(final_state["tool_calls"], 1):
                status = "✓" if tc.success else "✗"
                console.print(f"  {status} {i}. {tc.tool_name}({tc.arguments})")
        
        if final_state.get("verification_result"):
            console.print(f"\n[bold magenta]验证结果:[/bold magenta] {final_state['verification_result']}")
            
    except Exception as e:
        console.print(f"[bold red]Agent 执行错误:[/bold red] {e}")
        raise


def interactive_demo():
    """Interactive demo with user input."""
    console.print("\n[bold cyan]═══════════════════════════════════════════════════════[/bold cyan]")
    console.print("[bold cyan]  💬 SEED Agent v2.0 - 交互模式[/bold cyan]")
    console.print("[bold cyan]═══════════════════════════════════════════════════════[/bold cyan]\n")
    
    console.print("输入您的网络需求 (自然语言)，Agent 会智能规划和执行。")
    console.print("输入 'quit' 退出。\n")
    
    while True:
        try:
            user_input = console.input("[bold green]您的需求 > [/bold green]")
            
            if user_input.lower() in ('quit', 'exit', 'q'):
                console.print("\n[dim]Goodbye![/dim]")
                break
            
            if not user_input.strip():
                continue
            
            # Create state and run designer
            state = create_initial_state(user_input)
            
            console.print("\n[dim]Agent 思考中...[/dim]\n")
            result = designer_node(state)
            
            if result.get("design"):
                design = result["design"]
                console.print(f"\n[bold]📋 设计: {design.get('title', 'Untitled')}[/bold]")
                console.print(f"[dim]{design.get('topology_summary', '')}[/dim]")
                console.print("\n[bold]执行步骤:[/bold]")
                for i, step in enumerate(design.get("planned_steps", [])[:5], 1):
                    console.print(f"  {i}. {step}")
                if len(design.get("planned_steps", [])) > 5:
                    console.print(f"  ... 还有 {len(design['planned_steps']) - 5} 个步骤")
            
            console.print()
            
        except KeyboardInterrupt:
            console.print("\n[dim]Cancelled[/dim]")
            break
        except Exception as e:
            console.print(f"[red]Error: {e}[/red]\n")


def main():
    """Main entry point."""
    console.print(Panel.fit(
        "[bold]SEED Agent v2.0 真实演示[/bold]\n\n"
        "这是真正的 AI Agent，使用 LLM 进行推理和决策。\n"
        "不是预设脚本，而是动态智能规划！",
        title="🤖 SEED LangGraph Agent",
        border_style="cyan"
    ))
    
    console.print("\n选择演示模式:")
    console.print("  1. Designer 节点演示 (LLM 生成设计)")
    console.print("  2. 完整工作流演示 (自动确认)")
    console.print("  3. 交互模式 (手动输入)")
    console.print("  q. 退出\n")
    
    choice = console.input("[bold]请选择 (1/2/3/q): [/bold]")
    
    if choice == "1":
        demo_designer()
    elif choice == "2":
        demo_full_agent()
    elif choice == "3":
        interactive_demo()
    elif choice.lower() == "q":
        console.print("[dim]Goodbye![/dim]")
    else:
        console.print("[red]无效选择[/red]")


if __name__ == "__main__":
    main()
