#!/usr/bin/env python3
"""
Multi Claude Desktop - Launch multiple Claude Desktop instances with separate configs
"""
import json
import subprocess
import sys
import signal
import time
import os
from pathlib import Path

def get_config_path():
    """Get path to config file"""
    config_dir = Path.home() / '.config' / 'multi-claude'
    config_dir.mkdir(parents=True, exist_ok=True)
    return config_dir / 'config.json'

def get_pids_path():
    """Get path to PIDs file"""
    config_dir = Path.home() / '.config' / 'multi-claude'
    config_dir.mkdir(parents=True, exist_ok=True)
    return config_dir / 'pids.json'

def load_pids():
    """Load tracked PIDs"""
    pids_path = get_pids_path()
    if not pids_path.exists():
        return []
    
    with open(pids_path) as f:
        return json.load(f)

def save_pids(pids):
    """Save tracked PIDs"""
    pids_path = get_pids_path()
    with open(pids_path, 'w') as f:
        json.dump(pids, f, indent=2)

def is_process_running(pid):
    """Check if a process is still running"""
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False

def load_config():
    """Load configuration"""
    config_path = get_config_path()
    
    if not config_path.exists():
        return {"instances": 0, "config_dirs": []}
    
    with open(config_path) as f:
        return json.load(f)

def save_config(config):
    """Save configuration"""
    config_path = get_config_path()
    with open(config_path, 'w') as f:
        json.dump(config, f, indent=2)

def setup_instances(n):
    """Create config directories for N instances"""
    base_dir = Path.home() / '.config' / 'multi-claude'
    base_dir.mkdir(parents=True, exist_ok=True)
    
    config_dirs = []
    for i in range(1, n + 1):
        config_dir = base_dir / f'claude-desktop-{i}'
        config_dir.mkdir(parents=True, exist_ok=True)
        config_dirs.append(str(config_dir))
    
    config = {
        "instances": n,
        "config_dirs": config_dirs
    }
    save_config(config)
    
    print(f"✓ Created {n} Claude Desktop config directories:")
    for d in config_dirs:
        print(f"  {d}")

def get_process_children(pid):
    """Get all child PIDs of a process recursively"""
    try:
        result = subprocess.run(
            ['pgrep', '-P', str(pid)],
            capture_output=True,
            text=True
        )
        if result.returncode != 0 or not result.stdout.strip():
            return []
        
        children = []
        for child_pid in result.stdout.strip().split('\n'):
            child_pid = int(child_pid)
            children.append(child_pid)
            # Recursively get children of children
            children.extend(get_process_children(child_pid))
        
        return children
    except Exception:
        return []

def kill_process_tree(pid, config_dir, signal_type=signal.SIGTERM):
    """Kill a process and all its children"""
    # Get all descendants first
    children = get_process_children(pid)
    all_pids = [pid] + children
    
    print(f"  Killing process tree for PID {pid} ({config_dir})")
    if children:
        print(f"    Found {len(children)} child process(es)")
    
    # Kill all processes in the tree
    for p in all_pids:
        try:
            os.kill(p, signal_type)
        except ProcessLookupError:
            pass
        except PermissionError:
            print(f"    Warning: Permission denied for PID {p}")

def close_all():
    """Kill only claude-desktop processes tracked by this tool"""
    pids = load_pids()
    
    if not pids:
        print("No tracked claude-desktop processes")
        return
    
    print(f"Found {len(pids)} tracked process(es)")
    
    # First pass - graceful SIGTERM to entire process trees
    alive_pids = []
    for pid_info in pids:
        pid = pid_info['pid']
        config_dir = pid_info['config_dir']
        
        if is_process_running(pid):
            kill_process_tree(pid, config_dir, signal.SIGTERM)
            alive_pids.append(pid_info)
        else:
            print(f"  PID {pid} already dead")
    
    if not alive_pids:
        print("\n✓ All tracked processes already closed")
        save_pids([])
        return
    
    # Wait a bit for graceful shutdown
    print("\n  Waiting for graceful shutdown...")
    time.sleep(1.5)
    
    # Second pass - force kill if needed
    for pid_info in alive_pids:
        pid = pid_info['pid']
        config_dir = pid_info['config_dir']
        
        if is_process_running(pid):
            print(f"  Force-killing PID {pid} ({config_dir})...")
            kill_process_tree(pid, config_dir, signal.SIGKILL)
        
    # Clear the PIDs file
    save_pids([])
    print("\n✓ All tracked claude-desktop processes closed")

def find_pids_for_config_dir(config_dir):
    """Find all PIDs running with a specific user-data-dir"""
    try:
        pids = []
        # Iterate through all numeric directories in /proc
        for pid_dir in Path('/proc').iterdir():
            if not pid_dir.name.isdigit():
                continue
            
            try:
                pid = int(pid_dir.name)
                cmdline_path = pid_dir / 'cmdline'
                
                # Read the command line (null-separated)
                cmdline = cmdline_path.read_text()
                
                # Check if it's claude-desktop with our config_dir
                if 'claude-desktop' in cmdline and config_dir in cmdline:
                    pids.append(pid)
                    
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                # Process died or we don't have permission
                continue
        
        return pids
    except Exception:
        return []

def launch_all():
    """Start all Claude Desktop instances"""
    config = load_config()
    
    if config["instances"] == 0:
        print("No instances configured. Run:")
        print("  multi-claude-desktop --set-instances N")
        sys.exit(1)
    
    # Clean up any stale PIDs from previous runs
    old_pids = load_pids()
    active_pids = [p for p in old_pids if is_process_running(p['pid'])]
    
    if active_pids:
        print(f"Warning: {len(active_pids)} instance(s) already running")
        print("Run 'multi-claude-desktop --close' first if you want to restart")
        print()
    
    new_pids = []
    launched = 0
    
    for config_dir in config["config_dirs"]:
        try:
            # Launch the process
            proc = subprocess.Popen([
                'claude-desktop',
                f'--user-data-dir={config_dir}'
            ], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            
            # Wait for the actual Claude Desktop processes to spawn
            time.sleep(1.5)
            
            # Check if launcher failed
            if proc.poll() is not None and proc.returncode != 0:
                stdout, stderr = proc.communicate()
                print(f"❌ ERROR launching {config_dir}:")
                print(f"   Exit code: {proc.returncode}")
                if stderr:
                    print(f"   stderr: {stderr.decode()}")
                if stdout:
                    print(f"   stdout: {stdout.decode()}")
                continue
            
            # Find the actual Claude Desktop PIDs
            pids = find_pids_for_config_dir(config_dir)
            
            if pids:
                print(f"✓ Launched: {config_dir}")
                print(f"  Found PIDs: {', '.join(map(str, pids))}")
                for pid in pids:
                    new_pids.append({
                        'pid': pid,
                        'config_dir': config_dir
                    })
                launched += 1
            else:
                print(f"❌ WARNING: Launched {config_dir} but couldn't find PIDs")
                
        except FileNotFoundError:
            print(f"❌ ERROR: 'claude-desktop' not found in PATH")
            print("Try: which claude-desktop")
            sys.exit(1)
    
    # Save all PIDs (including any that were already running)
    all_pids = active_pids + new_pids
    save_pids(all_pids)
    
    print(f"\n✓ Launched {launched}/{config['instances']} new Claude Desktop instances")
    print(f"  Total tracked processes: {len(all_pids)}")

def list_instances():
    """Show configured instances and running processes"""
    config = load_config()
    
    if config["instances"] == 0:
        print("No instances configured.")
        print("Run: multi-claude-desktop --set-instances N")
        return
    
    print(f"Configured instances: {config['instances']}")
    for i, d in enumerate(config["config_dirs"], 1):
        print(f"  {i}. {d}")
    
    print()
    pids = load_pids()
    if pids:
        print(f"Running tracked processes: {len(pids)}")
        for pid_info in pids:
            pid = pid_info['pid']
            config_dir = pid_info['config_dir']
            status = "running" if is_process_running(pid) else "dead"
            print(f"  PID {pid}: {config_dir} [{status}]")
    else:
        print("No tracked processes running")

def main():
    """Main entry point"""
    import argparse
    
    parser = argparse.ArgumentParser(
        description='Launch multiple Claude Desktop instances with separate configs'
    )
    parser.add_argument(
        '--set-instances', 
        type=int, 
        metavar='N',
        help='Create N config directories'
    )
    parser.add_argument(
        '--list',
        action='store_true',
        help='List configured instances and tracked processes'
    )
    parser.add_argument(
        '--close',
        action='store_true',
        help='Close all tracked claude-desktop processes'
    )
    
    args = parser.parse_args()
    
    if args.set_instances:
        setup_instances(args.set_instances)
    elif args.list:
        list_instances()
    elif args.close:
        close_all()
    else:
        launch_all()

if __name__ == '__main__':
    main()