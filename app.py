from flask import Flask, request, jsonify
from flask_cors import CORS
import requests
from bs4 import BeautifulSoup
import time
import re
import json
from datetime import datetime, timedelta
import pytz

app = Flask(__name__)
CORS(app, resources={r"/*": {"origins": ["https://herrynwf.github.io", "http://localhost:8000", "http://127.0.0.1:8000"]}})

# Configuration for simulation testing
SIMULATION_MODE = False  # Set to True for testing, False for production
SIMULATION_DATE = "2025-10-09 10:51:00"  # Sep 10, 3:30 PM ET (within past 30 days, market open)

def get_current_time():
    """Get current time (real or simulated)"""
    if SIMULATION_MODE:
        et_tz = pytz.timezone('America/New_York')
        # Parse simulation date and set timezone
        sim_dt = datetime.strptime(SIMULATION_DATE, "%Y-%m-%d %H:%M:%S")
        return et_tz.localize(sim_dt)
    else:
        et_tz = pytz.timezone('America/New_York')
        return datetime.now(et_tz)

def get_market_status():
    """Get market status (simplified version)"""
    
    now_et = get_current_time()
    
    # Check if it's a trading day (Monday to Friday)
    weekday = now_et.weekday()  # 0=Monday, 6=Sunday
    weekday_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    
    if weekday >= 5:  # Weekend
        # Calculate time to next Monday 9:30am
        days_until_monday = (7 - weekday)
        next_monday = now_et + timedelta(days=days_until_monday)
        next_open = next_monday.replace(hour=9, minute=30, second=0, microsecond=0)
        
        time_to_open = next_open - now_et
        days = time_to_open.days
        hours, remainder = divmod(time_to_open.seconds, 3600)
        minutes = remainder // 60
        
        return {
            'status': 'market_closed',
            'message': f'Market closed, countdown to open: {days} days {hours} hours {minutes} minutes',
            'countdown': f'{days} days {hours:02d}:{minutes:02d}',
            'current_time': now_et.strftime(f'%Y-%m-%d %H:%M:%S ET ({weekday_names[weekday]})')
        }
    
    # Trading day
    market_open = now_et.replace(hour=9, minute=30, second=0, microsecond=0)
    market_close = now_et.replace(hour=16, minute=0, second=0, microsecond=0)
    volume_available_time = now_et.replace(hour=10, minute=0, second=0, microsecond=0)
    
    if now_et < market_open or now_et > market_close:
        # Market closed - calculate time to next open
        if now_et > market_close:
            # After today's close, calculate to tomorrow's open
            tomorrow = now_et + timedelta(days=1)
            next_open = tomorrow.replace(hour=9, minute=30, second=0, microsecond=0)
            
            # If tomorrow is weekend, push to next Monday
            if tomorrow.weekday() >= 5:
                days_to_monday = (7 - tomorrow.weekday())
                next_open = next_open + timedelta(days=days_to_monday)
        else:
            # Before today's open
            next_open = market_open
        
        time_to_open = next_open - now_et
        
        if time_to_open.days > 0:
            days = time_to_open.days
            hours, remainder = divmod(time_to_open.seconds, 3600)
            minutes = remainder // 60
            countdown = f'{days} days {hours} hours {minutes} minutes'
        else:
            hours, remainder = divmod(time_to_open.seconds, 3600)
            minutes = remainder // 60
            countdown = f'{hours} hours {minutes} minutes'
        
        return {
            'status': 'market_closed',
            'message': f'Market closed, countdown to open: {countdown}',
            'countdown': countdown,
            'current_time': now_et.strftime(f'%Y-%m-%d %H:%M:%S ET ({weekday_names[weekday]})')
        }
    
    elif now_et < volume_available_time:
        # Case 1: Market open but 9:30am-10:00am data not ready yet
        return {
            'status': 'data_pending',
            'message': 'Market open, 9:30am-10:00am volume data updating...',
            'current_time': now_et.strftime(f'%Y-%m-%d %H:%M:%S ET ({weekday_names[weekday]})')
        }
    
    else:
        # Case 2: Market open and 9:30am-10:00am data should be available
        return {
            'status': 'data_available',
            'message': 'Market open, 9:30am-10:00am volume data available',
            'current_time': now_et.strftime(f'%Y-%m-%d %H:%M:%S ET ({weekday_names[weekday]})')
        }

def get_or_high(symbol):

    """Get today's Opening Range (9:30-9:50am) High price from 5-min bars"""
    
    try:
        now_et = get_current_time()
        market_status = get_market_status()
        
        # Market closed - no OR data
        if market_status['status'] == 'market_closed':
            return {
                'success': False,
                'status': 'market_closed',
                'or_high': None,
                'message': 'Market closed'
            }
        
        # Before 9:50am - OR not complete
        or_complete_time = now_et.replace(hour=9, minute=50, second=0, microsecond=0)
        if now_et < or_complete_time:
            return {
                'success': False,
                'status': 'pending',
                'or_high': None,
                'message': 'OR data pending (before 9:50am)'
            }
        
        # Fetch 5m interval data for today
        today_start = now_et.replace(hour=0, minute=0, second=0, microsecond=0)
        period1 = int(today_start.timestamp())
        period2 = int(now_et.timestamp())
        
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        params = {
            'period1': period1,
            'period2': period2,
            'interval': '5m',
            'includePrePost': 'true',
            'events': 'div,split,earn',
            'lang': 'en-US',
            'region': 'US'
        }
        
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        
        response = requests.get(url, params=params, headers=headers, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        if 'chart' not in data or not data['chart']['result']:
            return {'success': False, 'status': 'error', 'or_high': None, 'message': 'API error'}
        
        chart_data = data['chart']['result'][0]
        timestamps = chart_data['timestamp']
        highs = chart_data['indicators']['quote'][0]['high']
        
        # Collect 9:30-9:50 highs (4 bars: 9:30, 9:35, 9:40, 9:45)
        or_highs = []
        
        for i, timestamp in enumerate(timestamps):
            if highs[i] is None:
                continue
                
            dt = datetime.fromtimestamp(timestamp, tz=pytz.timezone('America/New_York'))
            
            # Check if it's today and in 9:30-9:50 range
            if (dt.date() == now_et.date() and 
                dt.hour == 9 and 
                dt.minute >= 30 and dt.minute < 50):
                
                or_highs.append({
                    'time': dt.strftime('%H:%M'),
                    'high': float(highs[i])
                })
                print(f"Found {dt.strftime('%H:%M')} high: ${highs[i]:.2f}")
        
        if len(or_highs) == 0:
            return {'success': False, 'status': 'not_found', 'or_high': None, 'message': 'OR data not found'}
        
        # Get max high from 4 bars
        or_high = max(bar['high'] for bar in or_highs)
        print(f"OR High (9:30-9:50): ${or_high:.2f} from {len(or_highs)} bars")
        
        return {
            'success': True,
            'status': 'available',
            'or_high': or_high,
            'message': f'OR High from {len(or_highs)} bars (9:30-9:50)'
        }
        
    except Exception as e:
        return {'success': False, 'status': 'error', 'or_high': None, 'message': str(e)}

def check_price_breakout(symbol, or_high):
    """Check if any close price between 9:50-10:20 breaks OR High"""
    
    try:
        now_et = get_current_time()
        market_status = get_market_status()
        
        # Market closed
        if market_status['status'] == 'market_closed':
            return {
                'success': False,
                'status': 'market_closed',
                'breakout': 'N/A',
                'message': 'Market closed'
            }
        
        # Before 9:50am
        breakout_start = now_et.replace(hour=9, minute=50, second=0, microsecond=0)
        if now_et < breakout_start:
            return {
                'success': False,
                'status': 'pending',
                'breakout': 'Pending',
                'message': 'Breakout window not started (before 9:50am)'
            }
        
        # Determine check end time (min of now or 10:20)
        breakout_end = now_et.replace(hour=10, minute=20, second=0, microsecond=0)
        check_until = min(now_et, breakout_end)
        
        # Fetch 1m interval data
        period1 = int(breakout_start.timestamp())
        period2 = int(check_until.timestamp())
        
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        params = {
            'period1': period1,
            'period2': period2,
            'interval': '1m',
            'includePrePost': 'true',
            'events': 'div,split,earn',
            'lang': 'en-US',
            'region': 'US'
        }
        
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        
        response = requests.get(url, params=params, headers=headers, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        if 'chart' not in data or not data['chart']['result']:
            return {'success': False, 'status': 'error', 'breakout': 'Error', 'message': 'API error'}
        
        chart_data = data['chart']['result'][0]
        timestamps = chart_data['timestamp']
        closes = chart_data['indicators']['quote'][0]['close']
        
        # Check any close >= OR High
        for i, timestamp in enumerate(timestamps):
            if closes[i] is None:
                continue
                
            close_price = float(closes[i])
            
            if close_price >= or_high:
                dt = datetime.fromtimestamp(timestamp, tz=pytz.timezone('America/New_York'))
                print(f"Breakout detected at {dt.strftime('%H:%M')}: ${close_price:.2f} >= ${or_high:.2f}")
                
                return {
                    'success': True,
                    'status': 'pass',
                    'breakout': 'Pass',
                    'breakout_time': dt.strftime('%H:%M'),
                    'breakout_price': close_price,
                    'message': f'Breakout at {dt.strftime("%H:%M")}'
                }
        
        # No breakout found
        return {
            'success': True,
            'status': 'fail',
            'breakout': 'Fail',
            'message': 'No breakout detected (9:50-10:20)'
        }
        
    except Exception as e:
        return {'success': False, 'status': 'error', 'breakout': 'Error', 'message': str(e)}
        
def get_5min_volumes(symbol):
    """Get today's 5-min volumes from 9:30-10:20"""
    
    try:
        now_et = get_current_time()
        market_status = get_market_status()
        
        # Market closed - get historical data
        if market_status['status'] == 'market_closed':
            fetch_until = now_et.replace(hour=10, minute=20, second=0, microsecond=0)
        else:
            # Market open - fetch until current time or 10:20
            fetch_until = min(now_et, now_et.replace(hour=10, minute=20, second=0, microsecond=0))
        
        # Fetch from 9:30
        start_time = now_et.replace(hour=9, minute=30, second=0, microsecond=0)
        period1 = int(start_time.timestamp())
        period2 = int(fetch_until.timestamp())
        
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        params = {
            'period1': period1,
            'period2': period2,
            'interval': '5m',
            'includePrePost': 'true',
            'events': 'div,split,earn',
            'lang': 'en-US',
            'region': 'US'
        }
        
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        
        response = requests.get(url, params=params, headers=headers, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        if 'chart' not in data or not data['chart']['result']:
            return {'success': False, 'error': 'API error'}
        
        chart_data = data['chart']['result'][0]
        timestamps = chart_data['timestamp']
        volumes = chart_data['indicators']['quote'][0]['volume']
        
        # Collect 5-min volumes
        volume_data = []
        for i, timestamp in enumerate(timestamps):
            if volumes[i] is None or volumes[i] == 0:
                continue
                
            dt = datetime.fromtimestamp(timestamp, tz=pytz.timezone('America/New_York'))
            
            if dt.date() == now_et.date() and dt.hour >= 9 and dt.hour < 11:
                volume_data.append({
                    'time': dt.strftime('%H:%M'),
                    'timestamp': timestamp,
                    'volume': int(volumes[i])
                })
                print(f"Found {dt.strftime('%H:%M')} volume: {volumes[i]:,.0f}")
        
        return {
            'success': True,
            'volumes': volume_data
        }
        
    except Exception as e:
        return {'success': False, 'error': str(e)}

def get_historical_5min_volumes(symbol, days_back=5):
    """Get past 5 days 5-min volumes for comparison"""
    
    try:
        now_et = get_current_time()
        
        # Go back 10 days to ensure we get 5 trading days
        start_date = now_et - timedelta(days=10)
        period1 = int(start_date.timestamp())
        period2 = int(now_et.timestamp())
        
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        params = {
            'period1': period1,
            'period2': period2,
            'interval': '5m',
            'includePrePost': 'true',
            'events': 'div,split,earn',
            'lang': 'en-US',
            'region': 'US'
        }
        
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        
        response = requests.get(url, params=params, headers=headers, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        if 'chart' not in data or not data['chart']['result']:
            return {'success': False, 'error': 'API error'}
        
        chart_data = data['chart']['result'][0]
        timestamps = chart_data['timestamp']
        volumes = chart_data['indicators']['quote'][0]['volume']
        
        # Organize by date and time slot
        volume_by_slot = {}  # {time_slot: [vol1, vol2, vol3, vol4, vol5]}
        
        for i, timestamp in enumerate(timestamps):
            if volumes[i] is None or volumes[i] == 0:
                continue
                
            dt = datetime.fromtimestamp(timestamp, tz=pytz.timezone('America/New_York'))
            time_slot = dt.strftime('%H:%M')
            date_str = dt.strftime('%Y-%m-%d')
            
            # Only collect 9:30-10:20 slots, exclude today
            if (dt.hour >= 9 and dt.hour < 11 and 
                dt.date() != now_et.date()):
                
                if time_slot not in volume_by_slot:
                    volume_by_slot[time_slot] = []
                
                volume_by_slot[time_slot].append({
                    'date': date_str,
                    'volume': int(volumes[i])
                })
        
        # Calculate average for each slot (take most recent 5 days)
        slot_averages = {}
        for time_slot, data_list in volume_by_slot.items():
            # Sort by date and take last 5
            data_list.sort(key=lambda x: x['date'], reverse=True)
            recent_5 = data_list[:5]
            
            if len(recent_5) > 0:
                avg_volume = sum(d['volume'] for d in recent_5) / len(recent_5)
                slot_averages[time_slot] = {
                    'average': int(avg_volume),
                    'count': len(recent_5),
                    'data': recent_5
                }
                print(f"Slot {time_slot} avg: {int(avg_volume):,} from {len(recent_5)} days")
        
        return {
            'success': True,
            'slot_averages': slot_averages
        }
        
    except Exception as e:
        return {'success': False, 'error': str(e)}

def check_volume_breakout_dynamic(symbol):
    """Check if any 5-min volume from 9:30-10:20 exceeds 1.5x historical average"""
    
    try:
        now_et = get_current_time()
        market_status = get_market_status()
        
        # Before 9:35 - no complete 5-min bar yet
        first_bar_complete = now_et.replace(hour=9, minute=35, second=0, microsecond=0)
        if market_status['status'] != 'market_closed' and now_et < first_bar_complete:
            return {
                'success': False,
                'status': 'pending',
                'signal': 'Pending',
                'message': 'Waiting for first 5-min bar (9:35)'
            }
        
        # Market closed - return N/A
        if market_status['status'] == 'market_closed':
            return {
                'success': False,
                'status': 'market_closed',
                'signal': 'N/A',
                'message': 'Market closed'
            }
        
        # Get today's 5-min volumes
        today_result = get_5min_volumes(symbol)
        if not today_result['success']:
            return {
                'success': False,
                'status': 'error',
                'signal': 'Error',
                'message': today_result.get('error', 'Unknown error')
            }
        
        # Get historical averages
        historical_result = get_historical_5min_volumes(symbol)
        if not historical_result['success']:
            return {
                'success': False,
                'status': 'error',
                'signal': 'Error',
                'message': historical_result.get('error', 'Unknown error')
            }
        
        today_volumes = today_result.get('volumes', [])
        slot_averages = historical_result.get('slot_averages', {})
        
        if not today_volumes:
            return {
                'success': False,
                'status': 'error',
                'signal': 'Error',
                'message': 'No volume data available'
            }
        
        # Check each time slot
        for vol_data in today_volumes:
            time_slot = vol_data['time']
            today_vol = vol_data['volume']
            
            if time_slot in slot_averages:
                avg_vol = slot_averages[time_slot]['average']
                threshold = avg_vol * 1.5
                
                if today_vol >= threshold:
                    ratio = today_vol / avg_vol if avg_vol > 0 else 0
                    print(f"Volume breakout at {time_slot}: {today_vol:,} >= {int(threshold):,}")
                    
                    return {
                        'success': True,
                        'status': 'pass',
                        'signal': 'Pass',
                        'time_slot': time_slot,
                        'today_volume': today_vol,
                        'average_volume': avg_vol,
                        'threshold': int(threshold),
                        'ratio': round(ratio, 2),
                        'message': f'Volume breakout at {time_slot}'
                    }
        
        # No breakout found
        return {
            'success': True,
            'status': 'fail',
            'signal': 'Fail',
            'message': 'No 5-min volume breakout detected (9:30-10:20)'
        }
        
    except Exception as e:
        print(f"Error in check_volume_breakout_dynamic: {str(e)}")
        return {
            'success': False,
            'status': 'error',
            'signal': 'Error',
            'message': str(e)
        }

def calculate_vwap(symbol, target_time):
    """Calculate VWAP from 9:30 to target_time using 1-min data"""
    
    try:
        now_et = get_current_time()
        
        # Fetch 1-min data from 9:30 to target time
        start_time = target_time.replace(hour=9, minute=30, second=0, microsecond=0)
        
        period1 = int(start_time.timestamp())
        period2 = int(target_time.timestamp())
        
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        params = {
            'period1': period1,
            'period2': period2,
            'interval': '1m',
            'includePrePost': 'false',  # 只要正常交易時段
            'events': 'div,split,earn',
            'lang': 'en-US',
            'region': 'US'
        }
        
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        
        response = requests.get(url, params=params, headers=headers, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        if 'chart' not in data or not data['chart']['result']:
            return {'success': False, 'vwap': None, 'error': 'API error'}
        
        chart_data = data['chart']['result'][0]
        timestamps = chart_data['timestamp']
        highs = chart_data['indicators']['quote'][0]['high']
        lows = chart_data['indicators']['quote'][0]['low']
        closes = chart_data['indicators']['quote'][0]['close']
        volumes = chart_data['indicators']['quote'][0]['volume']
        
        # Calculate VWAP
        cumulative_tpv = 0  # Typical Price × Volume
        cumulative_volume = 0
        
        for i in range(len(timestamps)):
            if highs[i] is None or lows[i] is None or closes[i] is None or volumes[i] is None:
                continue
            if volumes[i] == 0:
                continue
            
            typical_price = (highs[i] + lows[i] + closes[i]) / 3
            cumulative_tpv += typical_price * volumes[i]
            cumulative_volume += volumes[i]
        
        if cumulative_volume == 0:
            return {'success': False, 'vwap': None, 'error': 'No volume data'}
        
        vwap = cumulative_tpv / cumulative_volume
        
        print(f"VWAP at {target_time.strftime('%H:%M')}: ${vwap:.4f} (Volume: {cumulative_volume:,})")
        
        return {
            'success': True,
            'vwap': round(vwap, 4),
            'cumulative_volume': cumulative_volume
        }
        
    except Exception as e:
        print(f"Error calculating VWAP: {str(e)}")
        return {'success': False, 'vwap': None, 'error': str(e)}

def check_confirmation(symbol, or_high, breakout_time_str):
    """Check if two consecutive 5-min bars after breakout are >= OR High"""
    
    try:
        now_et = get_current_time()
        market_status = get_market_status()
        
        # Market closed - check historical data
        if market_status['status'] == 'market_closed':
            return check_confirmation_historical(symbol, or_high)
        
        # Parse breakout time to find corresponding 5-min bar
        breakout_hour, breakout_minute = map(int, breakout_time_str.split(':'))
        bar_minute = (breakout_minute // 5) * 5  # Round down to 5-min bar
        breakout_bar_time = now_et.replace(hour=breakout_hour, minute=bar_minute, second=0, microsecond=0)
        
        # Start checking from NEXT bar after breakout bar
        first_check_bar = breakout_bar_time + timedelta(minutes=5)
        second_check_bar = first_check_bar + timedelta(minutes=5)
        
        # Check if we have enough time for second bar
        if now_et < second_check_bar:
            return {
                'success': False,
                'status': 'pending',
                'confirmation': 'Pending',
                'message': 'Waiting for confirmation bars'
            }
        
        # Check if breakout is too late (after 10:20)
        cutoff_time = now_et.replace(hour=10, minute=20, second=0, microsecond=0)
        if breakout_bar_time > cutoff_time:
            return {
                'success': True,
                'status': 'fail',
                'confirmation': 'Fail',
                'message': 'Breakout too late (after 10:20)'
            }
        
        # Check if second bar exceeds 10:30
        bar2_limit = now_et.replace(hour=10, minute=30, second=0, microsecond=0)
        if second_check_bar > bar2_limit:
            return {
                'success': True,
                'status': 'fail',
                'confirmation': 'Fail',
                'message': 'Confirmation window exceeds 10:30'
            }
        
        # Fetch 5-min data from 9:50 to 10:30
        start_time = now_et.replace(hour=9, minute=50, second=0, microsecond=0)
        end_time = now_et.replace(hour=10, minute=30, second=0, microsecond=0)
        period1 = int(start_time.timestamp())
        period2 = int(min(now_et, end_time).timestamp())
        
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        params = {
            'period1': period1,
            'period2': period2,
            'interval': '5m',
            'includePrePost': 'true',
            'events': 'div,split,earn',
            'lang': 'en-US',
            'region': 'US'
        }
        
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        
        response = requests.get(url, params=params, headers=headers, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        if 'chart' not in data or not data['chart']['result']:
            return {'success': False, 'status': 'error', 'confirmation': 'Error', 'message': 'API error'}
        
        chart_data = data['chart']['result'][0]
        timestamps = chart_data['timestamp']
        closes = chart_data['indicators']['quote'][0]['close']
        
        # Build list of 5-min bars
        bars = []
        for i, timestamp in enumerate(timestamps):
            if closes[i] is None:
                continue
            dt = datetime.fromtimestamp(timestamp, tz=pytz.timezone('America/New_York'))
            if dt.date() == now_et.date():
                bars.append({
                    'time': dt.strftime('%H:%M'),
                    'timestamp': timestamp,
                    'close': float(closes[i]),
                    'datetime': dt
                })
        
        # Find the two bars to check
        bar1 = None
        bar2 = None
        
        for bar in bars:
            if bar['datetime'] == first_check_bar:
                bar1 = bar
            if bar['datetime'] == second_check_bar:
                bar2 = bar
        
        if not bar1 or not bar2:
            return {
                'success': False,
                'status': 'pending',
                'confirmation': 'Pending',
                'message': 'Waiting for confirmation bars'
            }
        
# Check both bars >= OR High
        bar1_pass = bar1['close'] >= or_high
        bar2_pass = bar2['close'] >= or_high
        
        if not (bar1_pass and bar2_pass):
            print(f"Confirmation Fail: Bar1 ${bar1['close']:.2f}, Bar2 ${bar2['close']:.2f} not both >= ${or_high:.2f}")
            return {
                'success': True,
                'status': 'fail',
                'confirmation': 'Fail',
                'message': f"Bar closes not both >= OR High"
            }
        
        # Calculate VWAP at bar1 and bar2 times
        vwap1_result = calculate_vwap(symbol, bar1['datetime'])
        vwap2_result = calculate_vwap(symbol, bar2['datetime'])
        
        if not vwap1_result['success'] or not vwap2_result['success']:
            return {
                'success': False,
                'status': 'error',
                'confirmation': 'Error',
                'message': 'Failed to calculate VWAP'
            }
        
        vwap1 = vwap1_result['vwap']
        vwap2 = vwap2_result['vwap']
        
        # Check bar2.close >= VWAP2
        bar2_above_vwap = bar2['close'] >= vwap2
        
        # Check VWAP slope > 0
        vwap_slope_positive = vwap2 > vwap1
        
        if bar2_above_vwap and vwap_slope_positive:
            print(f"Confirmation Pass: {bar1['time']} ${bar1['close']:.2f}, {bar2['time']} ${bar2['close']:.2f} >= ${or_high:.2f}")
            print(f"VWAP Check Pass: Bar2 ${bar2['close']:.2f} >= VWAP2 ${vwap2:.4f}, VWAP slope: ${vwap1:.4f} → ${vwap2:.4f}")
            return {
                'success': True,
                'status': 'pass',
                'confirmation': 'Pass',
                'vwap1': vwap1,
                'vwap2': vwap2,
                'message': f"Confirmed at {bar1['time']} and {bar2['time']} with VWAP support"
            }
        else:
            fail_reasons = []
            if not bar2_above_vwap:
                fail_reasons.append(f"Bar2 ${bar2['close']:.2f} < VWAP2 ${vwap2:.4f}")
            if not vwap_slope_positive:
                fail_reasons.append(f"VWAP declining: ${vwap1:.4f} → ${vwap2:.4f}")
            
            print(f"Confirmation Fail: {'; '.join(fail_reasons)}")
            return {
                'success': True,
                'status': 'fail',
                'confirmation': 'Fail',
                'vwap1': vwap1,
                'vwap2': vwap2,
                'message': f"VWAP conditions not met: {'; '.join(fail_reasons)}"
            }
        
    except Exception as e:
        print(f"Error in check_confirmation: {str(e)}")
        return {'success': False, 'status': 'error', 'confirmation': 'Error', 'message': str(e)}

def check_confirmation_historical(symbol, or_high):
    """Check confirmation for closed market (historical data)"""
    
    try:
        now_et = get_current_time()
        
        # Get today's 5-min data from 9:50-10:30
        start_time = now_et.replace(hour=9, minute=50, second=0, microsecond=0)
        end_time = now_et.replace(hour=10, minute=30, second=0, microsecond=0)
        
        period1 = int(start_time.timestamp())
        period2 = int(end_time.timestamp())
        
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        params = {
            'period1': period1,
            'period2': period2,
            'interval': '5m',
            'includePrePost': 'true',
            'events': 'div,split,earn',
            'lang': 'en-US',
            'region': 'US'
        }
        
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        
        response = requests.get(url, params=params, headers=headers, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        if 'chart' not in data or not data['chart']['result']:
            return {'success': False, 'status': 'error', 'confirmation': 'Error', 'message': 'API error'}
        
        chart_data = data['chart']['result'][0]
        timestamps = chart_data['timestamp']
        closes = chart_data['indicators']['quote'][0]['close']
        
# Check any consecutive two bars >= OR High (must be within 10:30)
        for i in range(len(timestamps) - 1):
            if closes[i] is None or closes[i+1] is None:
                continue
            
            close1 = float(closes[i])
            close2 = float(closes[i+1])
            
            dt1 = datetime.fromtimestamp(timestamps[i], tz=pytz.timezone('America/New_York'))
            dt2 = datetime.fromtimestamp(timestamps[i+1], tz=pytz.timezone('America/New_York'))
            
            # Ensure bar2 is within 10:30
            if dt2.hour > 10 or (dt2.hour == 10 and dt2.minute > 30):
                continue
            
            # Check both bars >= OR High
            if close1 >= or_high and close2 >= or_high:
                # Calculate VWAP at both times
                vwap1_result = calculate_vwap(symbol, dt1)
                vwap2_result = calculate_vwap(symbol, dt2)
                
                if vwap1_result['success'] and vwap2_result['success']:
                    vwap1 = vwap1_result['vwap']
                    vwap2 = vwap2_result['vwap']
                    
                    # Check VWAP conditions
                    if close2 >= vwap2 and vwap2 > vwap1:
                        print(f"Historical Confirmation Pass: {dt1.strftime('%H:%M')} and {dt2.strftime('%H:%M')} with VWAP support")
                        return {
                            'success': True,
                            'status': 'pass',
                            'confirmation': 'Pass',
                            'vwap1': vwap1,
                            'vwap2': vwap2,
                            'message': f"Confirmed at {dt1.strftime('%H:%M')} and {dt2.strftime('%H:%M')} with VWAP support"
                        }
        
        return {
            'success': True,
            'status': 'fail',
            'confirmation': 'Fail',
            'message': 'No consecutive bars meet all conditions (9:50-10:30)'
        }
        
    except Exception as e:
        print(f"Error in check_confirmation_historical: {str(e)}")
        return {'success': False, 'status': 'error', 'confirmation': 'Error', 'message': str(e)}

def check_sell_signal(symbol):
    """Check if current price breaks below recent two 5-min bars low"""

    try:
        now_et = get_current_time()
        market_status = get_market_status()

        # Market closed - no sell check
        if market_status['status'] == 'market_closed':
            return {
                'success': False,
                'sell_signal': False,
                'message': 'Market closed',
                'fetch_info_1m': None,
                'fetch_info_5m': None
            }

        # Need at least two complete 5-min bars (after 9:40)
        min_time = now_et.replace(hour=9, minute=40, second=0, microsecond=0)
        if now_et < min_time:
            return {
                'success': False,
                'sell_signal': False,
                'message': 'Not enough data (before 9:40)',
                'fetch_info_1m': None,
                'fetch_info_5m': None
            }

        # --- 1-min data fetch ---
        one_min_start = now_et - timedelta(minutes=5)
        period1_1m = int(one_min_start.timestamp())
        period2_1m = int(now_et.timestamp())

        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        params_1m = {
            'period1': period1_1m,
            'period2': period2_1m,
            'interval': '1m',
            'includePrePost': 'false',
            'events': 'div,split,earn',
            'lang': 'en-US',
            'region': 'US'
        }

        fetch_info_1m = {
            'interval': '1m',
            'period1': period1_1m,
            'period2': period2_1m,
            'url': url
        }
        print(f"[SELL LOGIC] Fetching 1-min data for {symbol}: {fetch_info_1m}")

        response_1m = requests.get(url, params=params_1m, headers={'User-Agent': 'Mozilla/5.0'}, timeout=10)
        response_1m.raise_for_status()
        data_1m = response_1m.json()

        if 'chart' not in data_1m or not data_1m['chart']['result']:
            return {
                'success': False,
                'sell_signal': False,
                'message': 'Failed to get 1-min data',
                'fetch_info_1m': fetch_info_1m,
                'fetch_info_5m': None
            }

        timestamps_1m = data_1m['chart']['result'][0]['timestamp']
        closes_1m = data_1m['chart']['result'][0]['indicators']['quote'][0].get('close', [])

        latest_close = None
        latest_close_time = None

        # Walk backwards through bars until we find the last *completed* one
        for ts, close in zip(reversed(timestamps_1m), reversed(closes_1m)):
            if close is None:
                continue
            dt = datetime.fromtimestamp(ts, tz=pytz.timezone('America/New_York'))
            # Only accept bars that have fully closed
            if dt < now_et.replace(second=0, microsecond=0):
                latest_close = float(close)
                latest_close_time = dt.strftime('%Y-%m-%d %H:%M:%S')
                break

        if latest_close is None:
            return {
                'success': False,
                'sell_signal': False,
                'message': 'No valid 1-min close found',
                'fetch_info_1m': fetch_info_1m,
                'fetch_info_5m': None
            }

        print(f"[SELL LOGIC] Latest completed 1-min bar close: {latest_close:.4f} at {latest_close_time}")


        # --- 5-min data fetch ---
        current_5min_bar = now_et.replace(minute=(now_et.minute // 5) * 5, second=0, microsecond=0)
        bar1_time = current_5min_bar - timedelta(minutes=5)
        bar2_time = current_5min_bar - timedelta(minutes=10)

        start_5m = bar2_time - timedelta(minutes=5)
        period1_5m = int(start_5m.timestamp())
        period2_5m = int(now_et.timestamp())

        params_5m = {
            'period1': period1_5m,
            'period2': period2_5m,
            'interval': '5m',
            'includePrePost': 'false',
            'events': 'div,split,earn',
            'lang': 'en-US',
            'region': 'US'
        }

        fetch_info_5m = {
            'interval': '5m',
            'period1': period1_5m,
            'period2': period2_5m,
            'url': url
        }
        print(f"[SELL LOGIC] Fetching 5-min data for {symbol}: {fetch_info_5m}")

        response_5m = requests.get(url, params=params_5m, headers={'User-Agent': 'Mozilla/5.0'}, timeout=10)
        response_5m.raise_for_status()
        data_5m = response_5m.json()

        if 'chart' not in data_5m or not data_5m['chart']['result']:
            return {
                'success': False,
                'sell_signal': False,
                'message': 'Failed to get 5-min data',
                'fetch_info_1m': fetch_info_1m,
                'fetch_info_5m': fetch_info_5m
            }

        chart_5m = data_5m['chart']['result'][0]
        timestamps_5m = chart_5m['timestamp']
        lows_5m = chart_5m['indicators']['quote'][0].get('low', [])

        bar1_low, bar2_low = None, None
        bar1_fetch_time, bar2_fetch_time = None, None

        for i, ts in enumerate(timestamps_5m):
            if i >= len(lows_5m) or lows_5m[i] is None:
                continue
            dt = datetime.fromtimestamp(ts, tz=pytz.timezone('America/New_York'))

            # allow ±60s tolerance
            if abs((dt - bar1_time).total_seconds()) < 60:
                bar1_low = float(lows_5m[i])
                bar1_fetch_time = dt.strftime('%Y-%m-%d %H:%M:%S')
            if abs((dt - bar2_time).total_seconds()) < 60:
                bar2_low = float(lows_5m[i])
                bar2_fetch_time = dt.strftime('%Y-%m-%d %H:%M:%S')

        if bar1_low is None or bar2_low is None:
            return {
                'success': False,
                'sell_signal': False,
                'message': 'Missing 5-min bar data',
                'latest_close': latest_close,
                'bar1_low': bar1_low,
                'bar2_low': bar2_low,
                'bar1_time': bar1_time.strftime('%H:%M'),
                'bar2_time': bar2_time.strftime('%H:%M'),
                'bar1_fetch_time': bar1_fetch_time,
                'bar2_fetch_time': bar2_fetch_time,
                'fetch_info_1m': fetch_info_1m,
                'fetch_info_5m': fetch_info_5m
            }

        # --- Sell condition ---
        min_low = min(bar1_low, bar2_low)
        sell_triggered = latest_close < min_low

        return {
            'success': True,
            'sell_signal': sell_triggered,
            'sell_price': latest_close if sell_triggered else None,
            'sell_time': now_et.strftime('%H:%M') if sell_triggered else None,
            'bar1_low': bar1_low,
            'bar2_low': bar2_low,
            'min_low': min_low,
            'latest_close': latest_close,
            'bar1_time': bar1_time.strftime('%H:%M'),
            'bar2_time': bar2_time.strftime('%H:%M'),
            'bar1_fetch_time': bar1_fetch_time,
            'bar2_fetch_time': bar2_fetch_time,
            'fetch_info_1m': fetch_info_1m,
            'fetch_info_5m': fetch_info_5m,
            'message': f"{'SELL' if sell_triggered else 'No sell'} check complete"
        }

    except Exception as e:
        import traceback
        traceback.print_exc()
        return {
            'success': False,
            'sell_signal': False,
            'message': f'Error: {str(e)}',
            'fetch_info_1m': fetch_info_1m if 'fetch_info_1m' in locals() else None,
            'fetch_info_5m': fetch_info_5m if 'fetch_info_5m' in locals() else None
        }
@app.route('/analyze', methods=['POST'])

def analyze_stock():
    stock_symbol = request.json.get('symbol', '').upper().strip()
    
    # Step 2: Validate stock symbol format
    validation_result = validate_stock_symbol(stock_symbol)
    
    if not validation_result['valid']:
        return jsonify({
            'symbol': stock_symbol,
            'message': validation_result['error'],
            'status': 'error'
        })
    
    # Step 3: Scrape Yahoo Finance page
    scrape_result = scrape_yahoo_finance(stock_symbol)
    
    if not scrape_result['success']:
        return jsonify({
            'symbol': stock_symbol,
            'message': scrape_result['error'],
            'status': 'error'
        })
    
# Step 4: Rule 1 - Dynamic 5-min Volume Breakout (9:30-10:20)
    volume_result = check_volume_breakout_dynamic(stock_symbol)
    market_status = get_market_status()
    
    # Rule 2: Check Price Breakout
    or_high_result = {'success': False, 'or_high': None, 'status': 'not_checked'}
    breakout_result = {'success': False, 'breakout': 'N/A', 'status': 'not_checked'}
    confirmation_result = {'success': False, 'confirmation': 'N/A', 'status': 'not_checked'}
    
    if volume_result.get('status') in ['pass', 'pending']:
        or_high_result = get_or_high(stock_symbol)
        
        if or_high_result['success']:
            breakout_result = check_price_breakout(stock_symbol, or_high_result['or_high'])
            
            # Rule 3: Check Confirmation (only if Rule 2 passes)
            if breakout_result['status'] == 'pass':
                confirmation_result = check_confirmation(
                    stock_symbol, 
                    or_high_result['or_high'],
                    breakout_result.get('breakout_time')
                )
    
    # Determine final signal
    final_signal = 'HOLD'
    final_explanation = ''
    
    if volume_result['status'] == 'pass':
        if breakout_result['status'] == 'pass':
            if confirmation_result['status'] == 'pass':
                final_signal = 'BUY'
                final_explanation = f"All Rules Pass. Volume: {volume_result['message']} | Breakout: {breakout_result['message']} | Confirmation: {confirmation_result['message']}"
            elif confirmation_result['status'] == 'fail':
                final_signal = 'HOLD'
                final_explanation = f"Rules 1+2 Pass, Rule 3 Fail. {volume_result['message']} | {confirmation_result['message']}"
            elif confirmation_result['status'] == 'pending':
                final_signal = 'HOLD'
                final_explanation = f"Rules 1+2 Pass, Rule 3 Pending. {volume_result['message']} | {confirmation_result['message']}"
        elif breakout_result['status'] == 'fail':
            final_signal = 'HOLD'
            final_explanation = f"Rule 1 Pass, Rule 2 Fail. {volume_result['message']} | {breakout_result['message']}"
        elif breakout_result['status'] == 'pending':
            final_signal = 'HOLD'
            final_explanation = f"Rule 1 Pass, Rule 2 Pending. {volume_result['message']} | {breakout_result['message']}"
    elif volume_result['status'] == 'fail':
        final_signal = 'HOLD'
        final_explanation = f"Rule 1 Fail. {volume_result['message']}"
    elif volume_result['status'] == 'pending':
        final_signal = 'HOLD'
        final_explanation = f"Rule 1 Pending. {volume_result['message']}"
    else:
        final_signal = 'Error'
        final_explanation = volume_result.get('message', 'Unknown error')
    
# Check sell signal
    sell_result = check_sell_signal(stock_symbol)
    
    return jsonify({
        'symbol': stock_symbol,
        'message': f'✅ {stock_symbol} analysis completed',
        'signal': final_signal,
        'volume_status': volume_result.get('status'),
        'volume_time_slot': volume_result.get('time_slot'),
        'volume_today': volume_result.get('today_volume'),
        'volume_average': volume_result.get('average_volume'),
        'volume_threshold': volume_result.get('threshold'),
        'volume_ratio': volume_result.get('ratio'),
        'or_high': or_high_result.get('or_high'),
        'or_high_status': or_high_result.get('status'),
        'breakout': breakout_result.get('breakout'),
        'breakout_status': breakout_result.get('status'),
        'breakout_message': breakout_result.get('message'),
        'breakout_price': breakout_result.get('breakout_price'),
        'confirmation': confirmation_result.get('confirmation'),
        'confirmation_status': confirmation_result.get('status'),
        'confirmation_message': confirmation_result.get('message'),
        'sell_signal': sell_result.get('sell_signal', False),
        'sell_price': sell_result.get('sell_price'),
        'sell_time': sell_result.get('sell_time'),
        'sell_message': sell_result.get('message'),
        'sell_latest_close': sell_result.get('latest_close'),
        'sell_bar1_low': sell_result.get('bar1_low'),
        'sell_bar2_low': sell_result.get('bar2_low'),
        'sell_min_low': sell_result.get('min_low'),
        'sell_bar1_time': sell_result.get('bar1_time'),
        'sell_bar2_time': sell_result.get('bar2_time'),
        'explanation': final_explanation,
        'market_status': market_status,
        'simulation_mode': SIMULATION_MODE,
        'status': 'success'
    })

def validate_stock_symbol(symbol):
    """Validate US stock symbol format"""
    
    # Empty check
    if not symbol:
        return {'valid': False, 'error': '❌ Stock symbol cannot be empty'}
    
    # Length check (US stocks usually 1-5 characters)
    if len(symbol) < 1 or len(symbol) > 5:
        return {'valid': False, 'error': f'❌ Invalid symbol length: {len(symbol)} characters'}
    
    # Character check (only allow letters)
    if not symbol.isalpha():
        return {'valid': False, 'error': '❌ Stock symbol can only contain letters'}
    
    # Common invalid symbols
    invalid_symbols = ['TEST', 'NULL', 'VOID']
    if symbol in invalid_symbols:
        return {'valid': False, 'error': f'❌ Invalid test symbol: {symbol}'}
    
    return {'valid': True, 'error': None}

def scrape_yahoo_finance(symbol):
    """Scrape Yahoo Finance stock page"""
    
    url = f"https://finance.yahoo.com/quote/{symbol}"
    
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
        'Accept-Encoding': 'gzip, deflate, br',
        'Connection': 'keep-alive',
        'Upgrade-Insecure-Requests': '1'
    }
    
    try:
        print(f"Scraping: {url}")
        
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        
        html_content = response.text
        html_length = len(html_content)
        
        print(f"Scrape successful: {html_length} characters")
        
        # Remove error checking - just return success
        return {
            'success': True,
            'html_content': html_content,
            'html_length': html_length,
            'url': url
        }
        
    except Exception as e:
        return {'success': False, 'error': f'Scraping failed: {str(e)}'}

def extract_volume_data(html_content, symbol):
    """Extract volume data from Yahoo Finance HTML"""
    
    try:
        soup = BeautifulSoup(html_content, 'html.parser')
        
        # Direct search for fin-streamer tag with volume
        volume_tag = soup.find('fin-streamer', {'data-field': 'regularMarketVolume'})
        
        if volume_tag:
            volume_value = volume_tag.get('data-value')
            if volume_value:
                # Clean and convert value
                clean_volume = volume_value.replace(',', '')
                try:
                    current_volume = int(clean_volume)
                    print(f"✅ fin-streamer found volume: {current_volume:,}")
                    
                    return {
                        'success': True,
                        'current_volume': current_volume,
                        'historical_volumes': [],
                        'source': 'fin-streamer',
                        'raw_value': volume_value
                    }
                except ValueError:
                    print(f"❌ Volume conversion failed: {volume_value}")
        
        return {
            'success': False,
            'error': '❌ Unable to find fin-streamer volume data'
        }
        
    except Exception as e:
        return {
            'success': False,
            'error': f'❌ Data extraction error: {str(e)}'
        }

if __name__ == '__main__':
    print("Starting Stock Analysis Tool...")
    print("Visit http://localhost:5000")
    app.run(debug=True, port=5000)

