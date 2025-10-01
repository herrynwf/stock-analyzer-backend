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
CORS(app, resources={r"/*": {"origins": "https://herrynwf.github.io"}})

# Configuration for simulation testing
SIMULATION_MODE = False  # Set to True for testing, False for production
SIMULATION_DATE = "2025-09-29 15:30:00"  # Sep 10, 3:30 PM ET (within past 30 days, market open)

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

def get_today_930am_volume(symbol):
    """Get today's 9:30am-10:00am volume (simplified version)"""
    
    try:
        market_status = get_market_status()
        
        # Case 3: Market closed
        if market_status['status'] == 'market_closed':
            return {
                'success': False, 
                'error': 'Market closed - 9:30am-10:00am volume not available',
                'status': 'market_closed',
                'countdown': market_status.get('countdown', '')
            }
        
        # Case 1: Data not ready yet
        if market_status['status'] == 'data_pending':
            return {
                'success': False, 
                'error': '⏳ 9:30am-10:00am volume data updating, please try later',
                'status': 'data_pending'
            }
        
        # Case 2: Data should be available, try to fetch
        now_et = get_current_time()
        
        # Today's start time
        today_start = now_et.replace(hour=0, minute=0, second=0, microsecond=0)
        
        period1 = int(today_start.timestamp())
        period2 = int(now_et.timestamp())
        
        url = f"https://query2.finance.yahoo.com/v8/finance/chart/{symbol}"
        
        params = {
            'period1': period1,
            'period2': period2,
            'interval': '30m',
            'includePrePost': 'true',
            'events': 'div,split,earn',
            'lang': 'en-US',
            'region': 'US'
        }
        
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        
        response = requests.get(url, params=params, headers=headers, timeout=10)
        print(f"API URL: {response.url}")
        print(f"Response status: {response.status_code}")
        print(f"Response text (first 200 chars): {response.text[:200]}")
        response.raise_for_status()
        
        data = response.json()
        
        if 'chart' not in data or not data['chart']['result']:
            return {'success': False, 'error': 'Unable to fetch today\'s data', 'status': 'api_error'}
        
        chart_data = data['chart']['result'][0]
        timestamps = chart_data['timestamp']
        volumes = chart_data['indicators']['quote'][0]['volume']
        
        # Find today's 9:30am volume
        for i, timestamp in enumerate(timestamps):
            if volumes[i] is None or volumes[i] == 0:
                continue
                
            dt = datetime.fromtimestamp(timestamp, tz=pytz.timezone('America/New_York'))
            
            # Check if it's today's first trading period
            if (dt.date() == now_et.date() and 
                dt.hour == 9 and dt.minute >= 30):
                
                volume = int(volumes[i])
                print(f"Found today's 9:30am-10:00am volume: {volume:,}")
                
                return {
                    'success': True,
                    'volume': volume,
                    'time': '9:30am-10:00am',
                    'date': dt.strftime('%b %d'),
                    'status': 'data_available'
                }
        
        return {'success': False, 'error': 'Today\'s 9:30am-10:00am data not found', 'status': 'no_data'}
        
    except Exception as e:
        return {'success': False, 'error': str(e), 'status': 'error'}

def get_historical_volumes_real(symbol):
    """Get real past 5 days 9:30am-10:00am volume (excluding today)"""
    
    try:
        now_et = get_current_time()
        
        # Calculate start date: go back 10 days to ensure we get 5 trading days excluding today
        start_date = now_et - timedelta(days=10)
        
        # Use current time for end date
        period1 = int(start_date.timestamp())
        period2 = int(now_et.timestamp())
        
        url = f"https://query2.finance.yahoo.com/v8/finance/chart/{symbol}"
        
        params = {
            'period1': period1,
            'period2': period2,
            'interval': '30m',
            'includePrePost': 'true',
            'events': 'div,split,earn',
            'lang': 'en-US',
            'region': 'US'
        }
        
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        
        print(f"Fetching {symbol} historical data (excluding today)...")
        print(f"Time range: {start_date.strftime('%Y-%m-%d')} to {now_et.strftime('%Y-%m-%d')}")
        
        response = requests.get(url, params=params, headers=headers, timeout=10)
        response.raise_for_status()
        
        data = response.json()
        
        if 'chart' not in data or not data['chart']['result']:
            return {'success': False, 'error': '❌ Yahoo API returned invalid data'}
        
        chart_data = data['chart']['result'][0]
        timestamps = chart_data['timestamp']
        volumes = chart_data['indicators']['quote'][0]['volume']
        
        print(f"Retrieved {len(timestamps)} data points")
        
        volumes_930am = extract_930am_volumes(timestamps, volumes, pytz.timezone('America/New_York'))
        
        return {
            'success': True,
            'volumes_930am': volumes_930am,
            'data_points': len(volumes_930am)
        }
        
    except requests.exceptions.RequestException as e:
        return {'success': False, 'error': f'❌ API request failed: {str(e)}'}
    except Exception as e:
        return {'success': False, 'error': f'❌ Data processing error: {str(e)}'}

def extract_930am_volumes(timestamps, volumes, et_tz):
    """Extract each day's 9:30am volume data"""
    
    volumes_930am = []
    daily_data = {}
    
    for i, timestamp in enumerate(timestamps):
        if volumes[i] is None or volumes[i] == 0:
            continue
            
        dt = datetime.fromtimestamp(timestamp, tz=et_tz)
        date_str = dt.strftime('%Y-%m-%d')
        
        # Only process normal trading hours (9:30am-4:00pm)
        if dt.hour >= 9 and dt.hour < 16:
            if date_str not in daily_data:
                daily_data[date_str] = []
            daily_data[date_str].append({
                'time': dt.strftime('%H:%M'),
                'volume': int(volumes[i]),
                'timestamp': timestamp
            })
    
    # Find first trading period (9:30am) volume for each day
    for date_str, day_volumes in daily_data.items():
        day_volumes.sort(key=lambda x: x['timestamp'])
        first_trading_volume = day_volumes[0]
        
        volumes_930am.append({
            'date': date_str,
            'time': first_trading_volume['time'],
            'volume': first_trading_volume['volume'],
            'timestamp': first_trading_volume['timestamp'],
            'date_formatted': datetime.fromtimestamp(first_trading_volume['timestamp'], tz=et_tz).strftime('%b %d')
        })
        
        print(f"Found {date_str} {first_trading_volume['time']}: {first_trading_volume['volume']:,}")
    
    # Sort by date and take only recent 5 trading days
    volumes_930am.sort(key=lambda x: x['timestamp'], reverse=True)
    return volumes_930am[:5]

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
    
    # Step 4: Get today's 9:30am volume data (simplified 3 cases)
    today_930am_result = get_today_930am_volume(stock_symbol)
    market_status = get_market_status()
    
    # Only 2 cases for volume display: available or not available
    if today_930am_result['success']:
        # Case: Data available
        current_volume_info = {
            'volume': today_930am_result['volume'],
            'display': f"{today_930am_result['volume']:,}",
            'type': 'data_available',
            'date': today_930am_result['date']
        }
    else:
        # Case: Data not available (any reason)
        current_volume_info = {
            'volume': 0,
            'display': "Not available",
            'type': 'not_available',
            'reason': today_930am_result['error']
        }
    
    print(f"Current volume status: {current_volume_info}")
    
    # Step 5: Get historical 5-day volume
    historical_result = get_historical_volumes_real(stock_symbol)
    
    if not historical_result['success']:
        return jsonify({
            'symbol': stock_symbol,
            'message': historical_result['error'],
            'status': 'error'
        })
    
    # Extract volume numbers
    historical_volumes_data = historical_result['volumes_930am']
    historical_volumes = [item['volume'] for item in historical_volumes_data]
    
    print(f"Historical volumes: {historical_volumes}")
    
    # Calculate signal (only when data is available)
    if current_volume_info['type'] == 'not_available':
        signal_result = {
            'signal': 'N/A',
            'explanation': current_volume_info['reason'],
            'five_day_average': int(sum(historical_volumes) / len(historical_volumes)) if historical_volumes else 0,
            'threshold': 0,
            'ratio': 0
        }
        current_volume = 0
    else:
        current_volume = current_volume_info['volume']
        signal_result = calculate_volume_signal(current_volume, historical_volumes)
    
    print(f"Signal result: {signal_result}")
    
    return jsonify({
        'symbol': stock_symbol,
        'message': f'✅ {stock_symbol} analysis completed',
        'signal': signal_result['signal'],
        'current_volume': current_volume,
        'current_volume_display': current_volume_info['display'],
        'current_volume_type': current_volume_info['type'],
        'five_day_average': signal_result['five_day_average'],
        'threshold': signal_result['threshold'],
        'ratio': signal_result['ratio'],
        'explanation': signal_result['explanation'],
        'historical_volumes': historical_volumes,
        'historical_details': historical_volumes_data,
        'market_status': market_status,
        'simulation_mode': SIMULATION_MODE,
        'status': 'success'
    })

def calculate_volume_signal(current_volume, historical_volumes):
    """Calculate volume signal"""
    
    # Calculate past 5-day average volume
    if len(historical_volumes) == 0:
        return {
            'signal': 'ERROR',
            'explanation': 'No historical data',
            'five_day_average': 0,
            'threshold': 0,
            'ratio': 0
        }
    
    five_day_average = sum(historical_volumes) / len(historical_volumes)
    
    # Calculate 1.5x threshold
    threshold = five_day_average * 1.5
    
    # Calculate ratio of current volume to average
    ratio = current_volume / five_day_average if five_day_average > 0 else 0
    
    # Determine signal
    if current_volume >= threshold:
        signal = 'BUY'
        explanation = f'Today\'s volume {current_volume:,} exceeds threshold {int(threshold):,} (1.5x average)'
    else:
        signal = 'HOLD'
        explanation = f'Today\'s volume {current_volume:,} below threshold {int(threshold):,} (1.5x average)'
    
    print(f"Calculation result: {signal}")
    print(f"Today's volume: {current_volume:,}")
    print(f"5-day average: {int(five_day_average):,}")
    print(f"1.5x threshold: {int(threshold):,}")
    print(f"Ratio: {ratio:.2f}x")
    
    return {
        'signal': signal,
        'explanation': explanation,
        'five_day_average': int(five_day_average),
        'threshold': int(threshold),
        'ratio': round(ratio, 2)
    }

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