#!/usr/bin/env python3
"""
Simple web application for running the high-dimensional regret minimization algorithm.
This version uses polling instead of WebSockets to avoid compatibility issues.
"""

import os
import sys
import subprocess
import threading
import time
import json
import hmac
from datetime import datetime
from flask import Flask, render_template, request, jsonify
import queue

app = Flask(__name__)

# Legacy globals (no longer used with session-based runners)
current_process = None
output_queue = queue.Queue()
input_queue = queue.Queue()
algorithm_output = []
algorithm_running = False

# Session-based runner registry
sessions = {}
sessions_lock = threading.Lock()

# UH-Random algorithm sessions
uh_sessions = {}
uh_sessions_lock = threading.Lock()

def get_runner(session_id, create_if_missing=False):
    if not session_id:
        return None
    with sessions_lock:
        runner = sessions.get(session_id)
        if runner is None and create_if_missing:
            runner = AlgorithmRunner()
            sessions[session_id] = runner
        return runner

def get_uh_runner(session_id, create_if_missing=False):
    if not session_id:
        return None
    with uh_sessions_lock:
        runner = uh_sessions.get(session_id)
        if runner is None and create_if_missing:
            runner = UHAlgorithmRunner()
            uh_sessions[session_id] = runner
        return runner

# --------- Debug logging helper ---------
DEBUG = os.environ.get('APP_DEBUG', '1') == '1'
def dlog(msg):
    if not DEBUG:
        return
    try:
        ts = datetime.utcnow().isoformat()
        print(f"[DEBUG {ts}] {msg}", flush=True)
    except Exception:
        pass
# --------- Custom JSON writer to keep each interaction on one line ---------
def write_sessions_with_singleline_interactions(records, filepath):
    try:
        lines = ['[']
        for idx, rec in enumerate(records):
            lines.append('  {')
            # Write non-interaction keys first, preserving order
            items = [(k, v) for k, v in rec.items() if k != 'interaction']
            for i, (k, v) in enumerate(items):
                import json as _json
                key = _json.dumps(k)
                val = _json.dumps(v, ensure_ascii=False)
                comma = ',' if (i < len(items) - 1 or ('interaction' in rec)) else ''
                lines.append(f'    {key}: {val}{comma}')
            # Write interaction array with one-line objects
            if 'interaction' in rec and isinstance(rec['interaction'], list):
                lines.append('    "interaction": [')
                for j, item in enumerate(rec['interaction']):
                    import json as _json
                    item_str = _json.dumps(item, separators=(',', ':'), ensure_ascii=False)
                    comma = ',' if j < len(rec['interaction']) - 1 else ''
                    lines.append(f'      {item_str}{comma}')
                lines.append('    ]')
            lines.append('  }' + (',' if idx < len(records) - 1 else ''))
        lines.append(']')
        with open(filepath, 'w') as f:
            f.write('\n'.join(lines) + ('\n' if lines and not lines[-1].endswith('\n') else ''))
    except Exception:
        # Fallback: dump compact if custom formatting fails
        try:
            import json as _json
            with open(filepath, 'w') as f:
                _json.dump(records, f)
        except Exception:
            pass


# --------- Data storage helpers (volume-aware) ---------
def get_data_dir():
    """Return a writable data directory, preferring /data or $DATA_DIR."""
    preferred = os.environ.get('DATA_DIR', '/data')
    try:
        os.makedirs(preferred, exist_ok=True)
        test_path = os.path.join(preferred, '.write_test')
        with open(test_path, 'w') as f:
            f.write('ok')
        os.remove(test_path)
        return preferred
    except Exception:
        # Fallback to local directory
        os.makedirs('.', exist_ok=True)
        return '.'

def read_json_array(filepath):
    try:
        with open(filepath, 'r') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return []

def append_json_array(filepath, item):
    data = read_json_array(filepath)
    data.append(item)
    # Ensure directory exists
    os.makedirs(os.path.dirname(filepath) or '.', exist_ok=True)
    with open(filepath, 'w') as f:
        json.dump(data, f, indent=2)

class AlgorithmRunner:
    def __init__(self):
        self.process = None
        self.is_running = False
        self.output_lines = []
        
    def start_algorithm(self, dataset_path="car.txt", use_real=False):
        """Start the C++ algorithm process"""
        try:
            # Ensure output directory exists for C++ intermediate files
            os.makedirs('output', exist_ok=True)
            
            # Build only if binary is missing and not explicitly skipped
            skip_build = os.environ.get('SKIP_BUILD', '0') == '1'
            if not skip_build and not os.path.exists('./run_web'):
                print("Building algorithm (real version)...")
                result = subprocess.run(["make", "web-real"], capture_output=True, text=True)
                if result.returncode != 0:
                    return False, f"Build failed: {result.stderr}"
            
            # Prepare environment for subprocess (propagate DATA_DIR and SESSION_ID)
            env_vars = os.environ.copy()

            dlog(f"[{id(self)}] starting run_web dataset={dataset_path}")
            # Start the algorithm process with the specified dataset
            self.process = subprocess.Popen(
                ["./run_web", dataset_path],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                universal_newlines=True,
                env=env_vars
            )
            
            self.is_running = True
            self.output_lines = []
            
            # Start output reading thread
            threading.Thread(target=self._read_output, daemon=True).start()
            
            dlog(f"[{id(self)}] started pid={self.process.pid}")
            return True, "Algorithm started successfully"
            
        except Exception as e:
            dlog(f"[{id(self)}] failed to start: {e}")
            return False, f"Failed to start algorithm: {str(e)}"
    
    def _read_output(self):
        """Read output from the algorithm process"""
        dlog(f"[{id(self)}] reader thread begin")
        while self.is_running and self.process:
            try:
                line = self.process.stdout.readline()
                if line:
                    line_s = line.rstrip('\n')
                    self.output_lines.append(line_s)
                    if line_s:
                        dlog(f"[{id(self)}] out: {line_s[:180]}")
                elif self.process.poll() is not None:
                    # Process has ended
                    dlog(f"[{id(self)}] EOF + process ended")
                    break
            except Exception as e:
                dlog(f"[{id(self)}] read error: {e}")
                break
        
        # Drain any remaining buffered output after process exit
        try:
            if self.process and self.process.stdout:
                tail = self.process.stdout.read()
                if tail:
                    for ln in tail.splitlines():
                        ln2 = ln.rstrip('\n')
                        self.output_lines.append(ln2)
                        if ln2:
                            dlog(f"[{id(self)}] tail: {ln2[:180]}")
        except Exception as e:
            # Non-fatal; best effort
            dlog(f"[{id(self)}] tail read error: {e}")

        # Mark not running and log exit code for diagnosis
        exit_code = None
        try:
            exit_code = self.process.poll() if self.process else None
        except Exception:
            exit_code = None
        dlog(f"[{id(self)}] process ended exit={exit_code}")
        self.is_running = False
        self.process = None
    
    def send_input(self, user_input):
        """Send user input to the algorithm process"""
        if self.process and self.is_running:
            try:
                self.process.stdin.write(user_input + '\n')
                self.process.stdin.flush()
                dlog(f"[{id(self)}] in: {user_input}")
                return True
            except Exception as e:
                dlog(f"[{id(self)}] send error: {e}")
                return False
        return False
    
    def stop_algorithm(self):
        """Stop the algorithm process"""
        self.is_running = False
        if self.process:
            self.process.terminate()
            self.process = None
    
    def get_output(self):
        """Get current output lines"""
        return self.output_lines.copy()
    
    def get_status(self):
        """Get current status"""
        state = {
            'running': self.is_running,
            'output': self.output_lines
        }
        dlog(f"[{id(self)}] get_status running={self.is_running} lines={len(self.output_lines)}")
        return state

class UHAlgorithmRunner:
    def __init__(self):
        self.process = None
        self.is_running = False
        self.output_lines = []
        self.selected_attributes = []
        
    def start_algorithm(self, attributes):
        """Start the UH-Random C++ algorithm process"""
        try:
            # Ensure output directory exists for C++ intermediate files
            os.makedirs('output', exist_ok=True)
            
            # Build UH-Random binary if it doesn't exist
            if not os.path.exists('./main_uh_random'):
                print("Building UH-Random algorithm...")
                result = subprocess.run(["make", "uh-random"], capture_output=True, text=True)
                if result.returncode != 0:
                    return False, f"Build failed: {result.stderr}"
            
            # Store selected attributes
            self.selected_attributes = attributes
            
            # Prepare environment for subprocess
            env_vars = os.environ.copy()
            
            # Start the UH-Random algorithm process
            self.process = subprocess.Popen(
                ["./main_uh_random", "car.txt"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                universal_newlines=True,
                env=env_vars
            )
            
            self.is_running = True
            self.output_lines = []
            
            # Start output reading thread
            threading.Thread(target=self._read_output, daemon=True).start()
            
            # Send the selected attributes to the process
            self._send_attributes()
            
            return True, "UH-Random algorithm started successfully"
            
        except Exception as e:
            return False, f"Failed to start UH-Random algorithm: {str(e)}"
    
    def _send_attributes(self):
        """Send selected attributes to the algorithm process"""
        if self.process and self.is_running:
            try:
                # Send number of final dimensions
                self.process.stdin.write(f"{len(self.selected_attributes)}\n")
                self.process.stdin.flush()
                
                # Send each dimension ID
                for attr in self.selected_attributes:
                    self.process.stdin.write(f"{attr['id']}\n")
                    self.process.stdin.flush()
                
                print(f"Sent {len(self.selected_attributes)} attributes to UH-Random algorithm")
            except Exception as e:
                print(f"Error sending attributes: {e}")
    
    def _read_output(self):
        """Read output from the algorithm process"""
        while self.is_running and self.process:
            try:
                line = self.process.stdout.readline()
                if line:
                    self.output_lines.append(line.rstrip())
                elif self.process.poll() is not None:
                    break
            except Exception as e:
                print(f"Error reading output: {e}")
                break
        
        exit_code = None
        try:
            exit_code = self.process.poll() if self.process else None
        except Exception:
            exit_code = None
        print(f"UH-Random algorithm process ended. exit_code={exit_code}")
        self.is_running = False
        self.process = None
    
    def send_input(self, user_input):
        """Send user input to the algorithm process"""
        if self.process and self.is_running:
            try:
                self.process.stdin.write(user_input + '\n')
                self.process.stdin.flush()
                return True
            except Exception as e:
                print(f"Error sending input: {e}")
                return False
        return False
    
    def stop_algorithm(self):
        """Stop the algorithm process"""
        self.is_running = False
        if self.process:
            self.process.terminate()
            self.process = None
    
    def get_output(self):
        """Get current output lines"""
        return self.output_lines.copy()
    
    def get_status(self):
        """Get current status"""
        return {
            'running': self.is_running,
            'output': self.output_lines
        }

# Removed single global runner in favor of per-session runners

@app.route('/')
def index():
    """Main page - redirect to consent first"""
    return render_template('consent.html')

@app.route('/consent')
def consent():
    """Consent page"""
    return render_template('consent.html')

@app.route('/part1')
def part1_instructions():
    """Part I instructions page"""
    return render_template('part1_instructions.html')

@app.route('/part2')
def part2_instructions():
    """Part II instructions page"""
    return render_template('part2_instructions.html')

@app.route('/algorithm')
def algorithm():
    """Main algorithm page"""
    return render_template('index_simple.html')

@app.route('/feedback')
def feedback():
    """Feedback page"""
    return render_template('feedback.html')

@app.route('/thank_you')
def thank_you():
    """Thank you page"""
    return render_template('thank_you.html')

@app.route('/attribute_selection')
def attribute_selection():
    """Attribute selection page"""
    return render_template('attribute_selection.html')

@app.route('/uh_random_algorithm')
def uh_random_algorithm():
    """UH-Random algorithm page"""
    return render_template('uh_random_algorithm.html')

@app.route('/mechanism_rating')
def mechanism_rating():
    """Mechanism comparison rating page"""
    return render_template('mechanism_rating.html')


@app.route('/result_preference')
def result_preference():
    """Compare final recommendations from both algorithms; record which the user prefers"""
    return render_template('result_preference.html')


@app.route('/start_algorithm', methods=['POST'])
def start_algorithm():
    """Start the algorithm for a specific session"""
    data = request.get_json() or {}
    session_id = data.get('session_id')
    if not session_id:
        return jsonify({'success': False, 'message': 'session_id is required'}), 400
    dataset = 'car.txt'  # Always use car.txt at repo root
    use_real = data.get('use_real', False)

    dlog(f"/start_algorithm session={session_id} use_real={use_real}")
    runner = get_runner(session_id, create_if_missing=True)
    # If a previous process exists, terminate before starting a new one
    if runner.is_running:
        dlog(f"/start_algorithm stopping previous run for session={session_id}")
        runner.stop_algorithm()
        time.sleep(0.2)

    # Ensure SESSION_ID is exported before starting subprocess
    os.environ['SESSION_ID'] = session_id
    success, message = runner.start_algorithm(dataset, use_real)
    dlog(f"/start_algorithm launched session={session_id} success={success} msg={message}")

    # Initialize a per-session scratch file path for interactions
    try:
        data_dir = get_data_dir()
        feedback_file = os.path.join(data_dir, 'user_feedback.json')
        try:
            with open(feedback_file, 'r') as f:
                existing = json.load(f)
        except Exception:
            existing = []

        if not isinstance(existing, list):
            existing = []

        # Only append a new skeleton if the last record already has core fields,
        # or file is empty. This avoids creating multiple skeletons in a row.
        need_new = True
        if len(existing) > 0 and isinstance(existing[-1], dict):
            last = existing[-1]
            if 'interaction' in last and not (('startTime' in last) or ('rating' in last) or ('ip' in last)):
                need_new = False
        if need_new:
            # Just append an empty stub to mark a new session; interactions will
            # accumulate in DATA_DIR/sessions/<SESSION_ID>.json until feedback is submitted
            existing.append({})

        write_sessions_with_singleline_interactions(existing, feedback_file)

        # SESSION_ID already exported above
    except Exception:
        # Non-fatal: continue even if logging init fails
        pass

    return jsonify({'success': success, 'message': message})

@app.route('/send_input', methods=['POST'])
def send_input():
    """Send user input to the algorithm for a specific session"""
    data = request.get_json() or {}
    session_id = data.get('session_id')
    if not session_id:
        return jsonify({'success': False, 'message': 'session_id is required'}), 400
    raw_input = str(data.get('input', '')).strip()

    # Validate integer input
    try:
        user_input = int(raw_input)
    except Exception:
        return jsonify({'success': False, 'message': 'Please enter an integer.'}), 400

    runner = get_runner(session_id)
    if not runner or not runner.is_running:
        return jsonify({'success': False, 'message': 'No active session'}), 400

    # Forward input
    dlog(f"/send_input session={session_id} input={user_input}")
    success = runner.send_input(str(user_input))
    dlog(f"/send_input session={session_id} ok={success}")
    return jsonify({'success': success, 'message': 'Input sent' if success else 'Failed to send input'})

@app.route('/stop_algorithm', methods=['POST'])
def stop_algorithm():
    """Stop the algorithm for a specific session"""
    data = request.get_json() or {}
    session_id = data.get('session_id')
    if not session_id:
        return jsonify({'success': False, 'message': 'session_id is required'}), 400
    runner = get_runner(session_id)
    if runner:
        runner.stop_algorithm()
        with sessions_lock:
            sessions.pop(session_id, None)
    return jsonify({'success': True, 'message': 'Algorithm stopped'})

@app.route('/get_status', methods=['POST'])
def get_status():
    """Get current algorithm status and output for a specific session"""
    data = request.get_json() or {}
    session_id = data.get('session_id')
    if not session_id:
        return jsonify({'running': False, 'output': [], 'error': 'session_id is required'}), 400
    runner = get_runner(session_id)
    if not runner:
        return jsonify({'running': False, 'output': []})
    state = runner.get_status()
    if not state.get('running'):
        dlog(f"/get_status session={session_id} running=false lines={len(state.get('output', []))}")
    return jsonify(state)

@app.route('/start_uh_algorithm', methods=['POST'])
def start_uh_algorithm():
    """Start the UH-Random algorithm for a specific session"""
    data = request.get_json() or {}
    session_id = data.get('session_id')
    if not session_id:
        return jsonify({'success': False, 'message': 'session_id is required'}), 400
    
    attributes = data.get('attributes', [])
    if not attributes or len(attributes) < 2 or len(attributes) > 7:
        return jsonify({'success': False, 'message': 'Please select 2-7 attributes'}), 400

    runner = get_uh_runner(session_id, create_if_missing=True)
    # If a previous process exists, terminate before starting a new one
    if runner.is_running:
        runner.stop_algorithm()
        time.sleep(0.2)

    success, message = runner.start_algorithm(attributes)
    return jsonify({'success': success, 'message': message})

@app.route('/send_uh_input', methods=['POST'])
def send_uh_input():
    """Send user input to the UH-Random algorithm for a specific session"""
    data = request.get_json() or {}
    session_id = data.get('session_id')
    if not session_id:
        return jsonify({'success': False, 'message': 'session_id is required'}), 400
    raw_input = str(data.get('input', '')).strip()

    # Validate integer input
    try:
        user_input = int(raw_input)
    except Exception:
        return jsonify({'success': False, 'message': 'Please enter an integer.'}), 400

    runner = get_uh_runner(session_id)
    if not runner or not runner.is_running:
        return jsonify({'success': False, 'message': 'No active UH-Random session'}), 400

    # Forward input
    success = runner.send_input(str(user_input))
    return jsonify({'success': success, 'message': 'Input sent' if success else 'Failed to send input'})

@app.route('/stop_uh_algorithm', methods=['POST'])
def stop_uh_algorithm():
    """Stop the UH-Random algorithm for a specific session"""
    data = request.get_json() or {}
    session_id = data.get('session_id')
    if not session_id:
        return jsonify({'success': False, 'message': 'session_id is required'}), 400
    runner = get_uh_runner(session_id)
    if runner:
        runner.stop_algorithm()
        with uh_sessions_lock:
            uh_sessions.pop(session_id, None)
    return jsonify({'success': True, 'message': 'UH-Random algorithm stopped'})

@app.route('/get_uh_status', methods=['POST'])
def get_uh_status():
    """Get current UH-Random algorithm status and output for a specific session"""
    data = request.get_json() or {}
    session_id = data.get('session_id')
    if not session_id:
        return jsonify({'running': False, 'output': [], 'error': 'session_id is required'}), 400
    runner = get_uh_runner(session_id)
    if not runner:
        return jsonify({'running': False, 'output': []})
    return jsonify(runner.get_status())

@app.route('/get_datasets')
def get_datasets():
    """Get list of available datasets. With root-level car.txt, return it if present."""
    datasets = []
    # Prefer root-level car.txt
    if os.path.exists('car.txt'):
        datasets.append('car.txt')
    # Backward compatibility: also include any .txt files in datasets/ if it exists
    datasets_dir = 'datasets'
    if os.path.isdir(datasets_dir):
        for file in os.listdir(datasets_dir):
            if file.endswith('.txt'):
                datasets.append(os.path.join(datasets_dir, file))
    return jsonify({'datasets': datasets})

@app.route('/map.json')
def get_dimension_map():
    """Serve the dimension mapping file"""
    try:
        with open('map.json', 'r') as f:
            import json
            return json.load(f)
    except FileNotFoundError:
        return jsonify({'error': 'Dimension mapping file not found'}), 404


# --------- Data inspection endpoints ---------
@app.route('/data/feedback.json')
def view_feedback():
    data_dir = get_data_dir()
    feedback_file = os.path.join(data_dir, 'user_feedback.json')
    return jsonify(read_json_array(feedback_file))

@app.route('/clear_data', methods=['POST'])
def clear_feedback_data():
    """Clear all feedback data"""
    try:
        admin_token = os.environ.get('ADMIN_TOKEN', '')
        if not admin_token:
            return jsonify({'success': False, 'error': 'Administrative access is not configured'}), 503

        authorization = request.headers.get('Authorization', '')
        scheme, separator, supplied_token = authorization.partition(' ')
        if separator != ' ' or scheme.lower() != 'bearer' or not hmac.compare_digest(supplied_token, admin_token):
            return jsonify({'success': False, 'error': 'Unauthorized'}), 401

        data_dir = get_data_dir()
        feedback_file = os.path.join(data_dir, 'user_feedback.json')
        
        # Write empty array to the file
        with open(feedback_file, 'w') as f:
            json.dump([], f)
        
        return jsonify({'success': True, 'message': 'All feedback data cleared'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/data/completions.json')
def view_completions():
    return jsonify({'error': 'Not stored'}), 404

@app.route('/study_completion', methods=['POST'])
def study_completion():
    """Record study completion data"""
    try:
        # Accept but do not persist separate completion records.
        data = request.get_json() or {}
        print("Study completion ping:")
        print(f"  Start Time: {data.get('startTime', 'N/A')}")
        print(f"  End Time: {data.get('endTime', 'N/A')}")
        print(f"  Questions Answered: {data.get('questionsAnswered', 0)}")
        print(f"  Completed: {data.get('completed', False)}")
        return jsonify({'success': True, 'message': 'OK'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/submit_feedback', methods=['POST'])
def submit_feedback():
    """Collect user feedback rating"""
    try:
        data = request.get_json() or {}
        
        # Validate ratings
        rating1 = data.get('rating1')
        rating2 = data.get('rating2')
        if (not rating1 or rating1 < 1 or rating1 > 10) or (not rating2 or rating2 < 1 or rating2 > 10):
            return jsonify({'success': False, 'error': 'Invalid rating'}), 400
        
        # Extract study info
        study = data.get('studyData', {}) or {}
        start_time = study.get('startTime', '')
        end_time = study.get('endTime', '')
        questions = study.get('questionsAnswered', 0)
        # Client IP (consider X-Forwarded-For when behind proxy)
        ip = request.headers.get('X-Forwarded-For', request.remote_addr)
        if ip and ',' in ip:
            ip = ip.split(',')[0].strip()
        
        # Prepare minimal record
        record = {
            'startTime': start_time,
            'endTime': end_time,
            'questions': questions,
            'rating1': rating1,
            'rating2': rating2,
            'ip': ip,
            'submission_time': datetime.now().isoformat()
        }
        
        # Merge this feedback into the latest session record so that
        # startTime/endTime/questions/ip/rating live at the same level as
        # the "interaction" array collected during the run.
        data_dir = get_data_dir()
        feedback_file = os.path.join(data_dir, 'user_feedback.json')

        # Load existing array (or create if missing)
        try:
            with open(feedback_file, 'r') as f:
                existing = json.load(f)
        except Exception:
            existing = []

        # Merge interactions from the per-session scratch file, then clear it
        try:
            sessions_dir = os.path.join(get_data_dir(), 'sessions')
            os.makedirs(sessions_dir, exist_ok=True)
            session_file = os.path.join(sessions_dir, os.environ.get('SESSION_ID', 'default') + '.json')
            interactions = []
            if os.path.exists(session_file):
                with open(session_file, 'r') as sf:
                    tmp_obj = json.load(sf)
                    interactions = tmp_obj.get('interaction', []) if isinstance(tmp_obj, dict) else []
                # Clear the session scratch after reading
                try:
                    os.remove(session_file)
                except Exception:
                    pass
            if interactions:
                record['interaction'] = interactions
        except Exception:
            pass

        # Decide whether to update the last record or append a new one
        if isinstance(existing, list) and len(existing) > 0 and isinstance(existing[-1], dict):
            last = existing[-1]
            # If last record doesn't yet have core fields, treat it as the current session
            if 'startTime' not in last and 'rating' not in last:
                last.update(record)
            else:
                existing.append(record)
        else:
            existing = [record]

        # Persist with one-line interactions
        write_sessions_with_singleline_interactions(existing, feedback_file)

        return jsonify({'success': True, 'message': 'Feedback recorded successfully', 'file': feedback_file})
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/submit_result_preference', methods=['POST'])
def submit_result_preference():
    """Record the user's recommendation preference and optional result snapshots."""
    try:
        data = request.get_json() or {}
        pref = data.get('preferred_algorithm')
        if pref not in (1, 2, 'both'):
            return jsonify({'success': False, 'error': 'preferred_algorithm must be 1, 2, or both'}), 400

        algo1 = data.get('algorithm1_recommendations')
        algo2 = data.get('algorithm2_recommendations')
        if algo1 is not None and not isinstance(algo1, list):
            return jsonify({'success': False, 'error': 'Invalid algorithm1_recommendations'}), 400
        if algo2 is not None and not isinstance(algo2, list):
            return jsonify({'success': False, 'error': 'Invalid algorithm2_recommendations'}), 400

        ip = request.headers.get('X-Forwarded-For', request.remote_addr)
        if ip and ',' in ip:
            ip = ip.split(',')[0].strip()

        record = {
            'preferred_algorithm': pref,
            'algorithm1_recommendations': algo1,
            'algorithm2_recommendations': algo2,
            'ip': ip,
            'result_preference_submission_time': datetime.now().isoformat()
        }

        data_dir = get_data_dir()
        feedback_file = os.path.join(data_dir, 'user_feedback.json')

        try:
            with open(feedback_file, 'r') as f:
                existing = json.load(f)
        except Exception:
            existing = []

        if isinstance(existing, list) and len(existing) > 0 and isinstance(existing[-1], dict):
            last = existing[-1]
            if 'preferred_algorithm' not in last:
                last.update(record)
            else:
                existing.append(record)
        else:
            existing = [record]

        write_sessions_with_singleline_interactions(existing, feedback_file)

        return jsonify({'success': True, 'message': 'Result preference recorded successfully', 'file': feedback_file})

    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/submit_mechanism_ratings', methods=['POST'])
def submit_mechanism_ratings():
    """Collect mechanism comparison ratings"""
    try:
        data = request.get_json() or {}
        
        # Validate ratings
        rating1 = data.get('mechanism_rating1')
        rating2 = data.get('mechanism_rating2')
        if (not rating1 or rating1 < 1 or rating1 > 10) or (not rating2 or rating2 < 1 or rating2 > 10):
            return jsonify({'success': False, 'error': 'Invalid rating'}), 400
        
        # Extract study info
        study = data.get('studyData', {}) or {}
        uh_random = data.get('uhRandomData', {}) or {}
        start_time = study.get('startTime', '')
        end_time = uh_random.get('endTime', '')
        questions = study.get('questionsAnswered', 0)
        uh_questions = uh_random.get('questionsAnswered', 0)
        
        # Client IP (consider X-Forwarded-For when behind proxy)
        ip = request.headers.get('X-Forwarded-For', request.remote_addr)
        if ip and ',' in ip:
            ip = ip.split(',')[0].strip()
        
        # Prepare record with mechanism ratings
        record = {
            'startTime': start_time,
            'endTime': end_time,
            'questions': questions,
            'uh_random_questions': uh_questions,
            'mechanism_rating1': rating1,  # Our algorithm rating
            'mechanism_rating2': rating2,  # Attribute selection rating
            'ip': ip,
            'submission_time': datetime.now().isoformat()
        }
        
        # Load existing feedback data
        data_dir = get_data_dir()
        feedback_file = os.path.join(data_dir, 'user_feedback.json')

        try:
            with open(feedback_file, 'r') as f:
                existing = json.load(f)
        except Exception:
            existing = []

        # Merge interactions from the per-session scratch file, then clear it
        try:
            sessions_dir = os.path.join(get_data_dir(), 'sessions')
            os.makedirs(sessions_dir, exist_ok=True)
            session_file = os.path.join(sessions_dir, os.environ.get('SESSION_ID', 'default') + '.json')
            interactions = []
            if os.path.exists(session_file):
                with open(session_file, 'r') as sf:
                    tmp_obj = json.load(sf)
                    interactions = tmp_obj.get('interaction', []) if isinstance(tmp_obj, dict) else []
                # Clear the session scratch after reading
                try:
                    os.remove(session_file)
                except Exception:
                    pass
            if interactions:
                record['interaction'] = interactions
        except Exception:
            pass

        # Decide whether to update the last record or append a new one
        if isinstance(existing, list) and len(existing) > 0 and isinstance(existing[-1], dict):
            last = existing[-1]
            # If last record doesn't yet have mechanism ratings, update it
            if 'mechanism_rating1' not in last:
                last.update(record)
            else:
                existing.append(record)
        else:
            existing = [record]

        # Persist with one-line interactions
        write_sessions_with_singleline_interactions(existing, feedback_file)

        return jsonify({'success': True, 'message': 'Mechanism ratings recorded successfully', 'file': feedback_file})
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

if __name__ == '__main__':
    # Create templates directory if it doesn't exist
    os.makedirs('templates', exist_ok=True)
    os.makedirs('static', exist_ok=True)
    
    # Get port from environment variable (for Railway/Heroku)
    port = int(os.environ.get('PORT', 5001))
    
    print("Starting simple web application...")
    print(f"Open your browser and go to: http://localhost:{port}")
    app.run(debug=False, host='0.0.0.0', port=port)
