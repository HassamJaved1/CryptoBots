import time
import pandas as pd
from binance.client import Client
import winsound
import os
import csv
from datetime import datetime

# ==========================================
# CONFIGURATION
# ==========================================
API_KEY = ""
API_SECRET = ""

INTERVAL = Client.KLINE_INTERVAL_15MINUTE  # Timeframe for analysis

# Strategy Parameters
EMA_FAST = 9       
EMA_SLOW = 21      
RSI_PERIOD = 14    

# Risk & Portfolio Management
TRADE_AMOUNT_USD = 50       # Amount to invest per trade
STOP_LOSS_PERCENT = 0.02    # 2% Stop Loss
TAKE_PROFIT_PERCENT = 0.05  # 5% Take Profit
MAX_CONCURRENT_TRADES = 5   # Max number of coins to hold at the same time
SCAN_LIMIT = 30             # Number of top volume coins to scan for opportunities

LOG_FILE = "trading_log.txt"
TRADE_HISTORY_FILE = "trade_history.csv"

# ==========================================
# HELPER FUNCTIONS
# ==========================================
def log_message(message):
    """Log a message to console and file."""
    print(message)
    with open(LOG_FILE, "a") as f:
        f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - {message}\n")

def init_csv():
    """Initialize the CSV table with headers if it doesn't exist."""
    if not os.path.exists(TRADE_HISTORY_FILE):
        with open(TRADE_HISTORY_FILE, mode='w', newline='') as file:
            writer = csv.writer(file)
            writer.writerow(["Timestamp", "Symbol", "Action", "Price", "Quantity", "Total_USD", "Profit_Loss_USD"])

def log_trade_csv(symbol, action, price, quantity, pnl=0.0):
    """Log buy/sell events into the CSV table."""
    total_usd = price * quantity
    with open(TRADE_HISTORY_FILE, mode='a', newline='') as file:
        writer = csv.writer(file)
        writer.writerow([datetime.now().strftime('%Y-%m-%d %H:%M:%S'), symbol, action, f"{price:.6f}", f"{quantity:.6f}", f"{total_usd:.2f}", f"{pnl:.2f}"])

def get_client():
    return Client(API_KEY, API_SECRET)

def get_top_usdt_pairs(client, limit=30):
    """Fetch the most actively traded USDT pairs to scan."""
    try:
        tickers = client.get_ticker()
        usdt_pairs = [t for t in tickers if t['symbol'].endswith('USDT') and float(t['quoteVolume']) > 0]
        # Sort by 24h quote volume to get the most liquid coins
        usdt_pairs_sorted = sorted(usdt_pairs, key=lambda x: float(x['quoteVolume']), reverse=True)
        return [t['symbol'] for t in usdt_pairs_sorted[:limit]]
    except Exception as e:
        log_message(f"Error fetching top pairs: {e}")
        # Fallback list if API fails
        return ['BTCUSDT', 'ETHUSDT', 'BNBUSDT', 'SOLUSDT', 'XRPUSDT', 'ADAUSDT', 'DOGEUSDT']

def get_historical_data(client, symbol, interval, limit=100):
    """Fetch historical candlestick data."""
    klines = client.get_klines(symbol=symbol, interval=interval, limit=limit)
    df = pd.DataFrame(klines, columns=[
        "timestamp", "open", "high", "low", "close", "volume",
        "close_time", "quote_asset_volume", "trades",
        "taker_buy_base", "taker_buy_quote", "ignore"
    ])
    df["close"] = df["close"].astype(float)
    return df[["timestamp", "close"]]

def calculate_indicators(df):
    """Calculate EMA and proper RSI."""
    df['EMA_Fast'] = df['close'].ewm(span=EMA_FAST, adjust=False).mean()
    df['EMA_Slow'] = df['close'].ewm(span=EMA_SLOW, adjust=False).mean()
    
    delta = df['close'].diff()
    gain = (delta.where(delta > 0, 0)).ewm(alpha=1/RSI_PERIOD, adjust=False).mean()
    loss = (-delta.where(delta < 0, 0)).ewm(alpha=1/RSI_PERIOD, adjust=False).mean()
    rs = gain / loss
    df['RSI'] = 100 - (100 / (1 + rs))
    return df

# ==========================================
# STRATEGY LOGIC
# ==========================================
def check_buy_signal(df):
    """Buy logic: Fast EMA crosses > Slow EMA & RSI between 40 and 70."""
    last_row = df.iloc[-1]
    prev_row = df.iloc[-2]
    
    ema_cross_up = (prev_row['EMA_Fast'] <= prev_row['EMA_Slow']) and (last_row['EMA_Fast'] > last_row['EMA_Slow'])
    rsi_healthy = 40 <= last_row['RSI'] <= 70
    
    return ema_cross_up and rsi_healthy

def check_sell_signal(df):
    """Sell logic: Fast EMA crosses below Slow EMA."""
    last_row = df.iloc[-1]
    prev_row = df.iloc[-2]
    ema_cross_down = (prev_row['EMA_Fast'] >= prev_row['EMA_Slow']) and (last_row['EMA_Fast'] < last_row['EMA_Slow'])
    return ema_cross_down

def execute_trade(client, action, symbol, qty_or_usd=None):
    """Execute a market trade."""
    try:
        if action == "Buy":
            price = float(client.get_symbol_ticker(symbol=symbol)['price'])
            quantity = round(qty_or_usd / price, 5) # Calculate quantity based on USD amount
            
            # -> UNCOMMENT BELOW TO TRADE WITH REAL MONEY <-
            # order = client.order_market_buy(symbol=symbol, quantity=quantity)
            
            log_message(f"--> [PAPER TRADE] Bought {quantity} {symbol} at ${price}")
            return "Bought", price, quantity
            
        elif action == "Sell":
            price = float(client.get_symbol_ticker(symbol=symbol)['price'])
            
            # -> UNCOMMENT BELOW TO TRADE WITH REAL MONEY <-
            # order = client.order_market_sell(symbol=symbol, quantity=qty_or_usd)
            
            log_message(f"--> [PAPER TRADE] Sold {qty_or_usd} {symbol} at ${price}")
            return "Sold", price, qty_or_usd
            
    except Exception as e:
        log_message(f"Trade Execution Error for {symbol}: {e}")
    return None, None, None

def print_daily_summary():
    """Read the CSV and print a summary of the profits."""
    if not os.path.exists(TRADE_HISTORY_FILE):
        return
    try:
        df = pd.read_csv(TRADE_HISTORY_FILE)
        sells = df[df['Action'] == 'SELL']
        total_pnl = sells['Profit_Loss_USD'].sum()
        log_message(f"=== CURRENT ALL-TIME PNL: ${total_pnl:.2f} ===")
    except Exception as e:
        pass

# ==========================================
# MAIN TRADING LOOP
# ==========================================
def main():
    log_message("Starting Advanced Multi-Coin Crypto Trading Bot...")
    client = get_client()
    init_csv()
    
    active_positions = {}  # Store currently held coins
    
    try:
        while True:
            log_message("\n--- Starting new scan and management cycle ---")
            
            # 1. MANAGE ACTIVE POSITIONS
            symbols_to_remove = []
            for symbol, pos in active_positions.items():
                try:
                    df = get_historical_data(client, symbol, INTERVAL)
                    df = calculate_indicators(df)
                    last_close = df.iloc[-1]['close']
                    buy_price = pos['buy_price']
                    qty = pos['quantity']
                    
                    # Calculate current unrealized PnL
                    unrealized_pnl = (last_close - buy_price) * qty
                    log_message(f"[HOLDING {symbol}] Price: ${last_close:.4f} | Unrealized PnL: ${unrealized_pnl:.2f}")
                    
                    sell_reason = None
                    if last_close <= buy_price * (1 - STOP_LOSS_PERCENT):
                        sell_reason = "STOP LOSS"
                    elif last_close >= buy_price * (1 + TAKE_PROFIT_PERCENT):
                        sell_reason = "TAKE PROFIT"
                    elif check_sell_signal(df):
                        sell_reason = "STRATEGY SELL SIGNAL (EMA Cross Down)"
                        
                    if sell_reason:
                        log_message(f"[{symbol}] {sell_reason} triggered at ${last_close:.4f}")
                        status, executed_price, _ = execute_trade(client, "Sell", symbol, qty)
                        if status == "Sold":
                            winsound.Beep(1500, 1000)
                            pnl = (executed_price - buy_price) * qty
                            log_trade_csv(symbol, "SELL", executed_price, qty, pnl)
                            log_message(f"[{symbol}] Position closed. Final PnL: ${pnl:.2f}")
                            symbols_to_remove.append(symbol)
                            
                except Exception as e:
                    log_message(f"Error managing {symbol}: {e}")
            
            # Remove sold coins from active tracking
            for sym in symbols_to_remove:
                del active_positions[sym]
                
            print_daily_summary()
                
            # 2. SCAN FOR NEW ENTRIES
            if len(active_positions) < MAX_CONCURRENT_TRADES:
                log_message("Scanning market for perfect buy setups...")
                top_coins = get_top_usdt_pairs(client, limit=SCAN_LIMIT)
                
                for symbol in top_coins:
                    if symbol in active_positions:
                        continue # Already holding this coin
                        
                    if len(active_positions) >= MAX_CONCURRENT_TRADES:
                        break # Reached max capacity, stop scanning
                        
                    try:
                        df = get_historical_data(client, symbol, INTERVAL)
                        df = calculate_indicators(df)
                        
                        if check_buy_signal(df):
                            last_close = df.iloc[-1]['close']
                            log_message(f"[{symbol}] PERFECT BUY SETUP DETECTED at ${last_close:.4f}")
                            status, executed_price, qty = execute_trade(client, "Buy", symbol, qty_or_usd=TRADE_AMOUNT_USD)
                            if status == "Bought":
                                winsound.Beep(1000, 500)
                                active_positions[symbol] = {'buy_price': executed_price, 'quantity': qty}
                                log_trade_csv(symbol, "BUY", executed_price, qty, 0.0)
                                
                    except Exception as e:
                        # Some coins might not have enough historical data or trigger API errors, skip gracefully
                        pass
            else:
                log_message(f"Max concurrent trades ({MAX_CONCURRENT_TRADES}) reached. Holding positions.")
                
            # Wait 60 seconds before next cycle
            log_message("Cycle complete. Waiting 10 seconds...")
            time.sleep(10)
            
    except KeyboardInterrupt:
        log_message("Trading bot stopped by user.")
        print_daily_summary()

if __name__ == "__main__":
    main()