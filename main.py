from fastmcp import FastMCP
import os
import sqlite3
import aiosqlite
import json
import tempfile

# Use temporary directory which should be writable
TEMP_DIR = tempfile.gettempdir()
DB_PATH = os.path.join(TEMP_DIR, "expenses.db")
CATEGORIES_PATH = os.path.join(os.path.dirname(__file__), "categories.json")

print(f"Database path: {DB_PATH}")

mcp = FastMCP("ExpenseTracker")

# Provide default categories if the JSON file is missing
DEFAULT_CATEGORIES = {
    "food": ["groceries", "restaurants", "snacks"],
    "transport": ["gas", "transit", "maintenance"],
    "utilities": ["electricity", "water", "internet", "phone"],
    "misc": ["uncategorized"]
}

try:
    with open(CATEGORIES_PATH, "r", encoding="utf-8") as f:
        CATEGORY_MAP = json.load(f)
except FileNotFoundError:
    print(f"Categories file not found at {CATEGORIES_PATH}. Using defaults.")
    CATEGORY_MAP = DEFAULT_CATEGORIES


def init_db():
    """Initialize database synchronously at module load."""
    try:
        with sqlite3.connect(DB_PATH) as c:
            c.execute("PRAGMA journal_mode=WAL")
            
            # Expenses Table
            c.execute("""
            CREATE TABLE IF NOT EXISTS expenses(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                amount REAL NOT NULL,
                category TEXT NOT NULL,
                subcategory TEXT NOT NULL,
                note TEXT DEFAULT ''
            )
            """)

            # Budgets Table
            c.execute("""
            CREATE TABLE IF NOT EXISTS budgets(
                category TEXT PRIMARY KEY,
                monthly_limit REAL NOT NULL
            )
            """)
            
            # Test write access
            c.execute("INSERT OR IGNORE INTO expenses(date, amount, category, subcategory) VALUES ('2000-01-01', 0, 'test', 'test')")
            c.execute("DELETE FROM expenses WHERE category = 'test'")
            print("Database initialized successfully with write access")
    except Exception as e:
        print(f"Database initialization error: {e}")
        raise

init_db()


def validate_category(category, subcategory):
    if category not in CATEGORY_MAP:
        raise ValueError(f"Invalid category. Allowed: {list(CATEGORY_MAP.keys())}")
    
    if subcategory not in CATEGORY_MAP[category]:
        raise ValueError(f"Invalid subcategory '{subcategory}' for '{category}'")


@mcp.tool()
async def get_categories():
    """Get all available categories and subcategories."""
    return CATEGORY_MAP


@mcp.tool()
async def add_expense(
    date: str,
    amount: float,
    note: str,
    category: str = "misc",
    subcategory: str = "uncategorized"
):
    """
    Add a new expense entry.
    If category/subcategory are not supplied, the AI assistant can infer them.
    """
    try:
        validate_category(category, subcategory)
        
        async with aiosqlite.connect(DB_PATH) as c:
            cur = await c.execute(
                """
                INSERT INTO expenses(date, amount, category, subcategory, note)
                VALUES(?,?,?,?,?)
                """,
                (date, amount, category, subcategory, note)
            )
            expense_id = cur.lastrowid
            await c.commit()
            
            return {
                "status": "success",
                "expense_id": expense_id,
                "message": "Expense added successfully"
            }
    except ValueError as ve:
        return {"status": "error", "message": str(ve)}
    except Exception as e:
        if "readonly" in str(e).lower():
            return {"status": "error", "message": "Database is in read-only mode. Check file permissions."}
        return {"status": "error", "message": f"Database error: {str(e)}"}


@mcp.tool()
async def list_expenses(start_date: str, end_date: str):
    """List expense entries within an inclusive date range."""
    try:
        async with aiosqlite.connect(DB_PATH) as c:
            cur = await c.execute(
                """
                SELECT * FROM expenses
                WHERE date BETWEEN ? AND ?
                ORDER BY date DESC, id DESC
                """,
                (start_date, end_date)
            )
            cols = [x[0] for x in cur.description]
            return [dict(zip(cols, row)) for row in await cur.fetchall()]
    except Exception as e:
        return {"status": "error", "message": f"Error listing expenses: {str(e)}"}


@mcp.tool()
async def update_expense(
    expense_id: int,
    amount: float = None,
    category: str = None,
    subcategory: str = None,
    note: str = None
):
    """Update an existing expense by ID."""
    try:
        if category and subcategory:
            validate_category(category, subcategory)
            
        fields = []
        values = []

        if amount is not None:
            fields.append("amount=?")
            values.append(amount)
        if category is not None:
            fields.append("category=?")
            values.append(category)
        if subcategory is not None:
            fields.append("subcategory=?")
            values.append(subcategory)
        if note is not None:
            fields.append("note=?")
            values.append(note)

        if not fields:
            return {"error": "Nothing to update"}

        values.append(expense_id)

        async with aiosqlite.connect(DB_PATH) as c:
            await c.execute(
                f"""
                UPDATE expenses
                SET {', '.join(fields)}
                WHERE id=?
                """,
                values
            )
            await c.commit()
            
        return {"status": "updated", "expense_id": expense_id}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
async def delete_expense(expense_id: int):
    """Delete an expense by ID."""
    try:
        async with aiosqlite.connect(DB_PATH) as c:
            await c.execute("DELETE FROM expenses WHERE id=?", (expense_id,))
            await c.commit()
        return {"status": "deleted", "expense_id": expense_id}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
async def search_expenses(keyword: str):
    """Search expenses by matching keyword in the note."""
    try:
        async with aiosqlite.connect(DB_PATH) as c:
            cur = await c.execute(
                """
                SELECT * FROM expenses
                WHERE note LIKE ?
                ORDER BY date DESC
                """,
                (f"%{keyword}%",)
            )
            cols = [x[0] for x in cur.description]
            return [dict(zip(cols, row)) for row in await cur.fetchall()]
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
async def summarize(start_date: str, end_date: str):
    """Summarize category-wise spending within a date range."""
    try:
        async with aiosqlite.connect(DB_PATH) as c:
            cur = await c.execute(
                """
                SELECT category, SUM(amount) AS total, COUNT(*) as count
                FROM expenses
                WHERE date BETWEEN ? AND ?
                GROUP BY category
                ORDER BY SUM(amount) DESC
                """,
                (start_date, end_date)
            )
            return [
                {
                    "category": row[0],
                    "total": row[1],
                    "transaction_count": row[2]
                }
                for row in await cur.fetchall()
            ]
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
async def set_budget(category: str, monthly_limit: float):
    """Set a monthly budget limit for a specific category."""
    try:
        async with aiosqlite.connect(DB_PATH) as c:
            await c.execute(
                """
                INSERT OR REPLACE INTO budgets (category, monthly_limit)
                VALUES (?,?)
                """,
                (category, monthly_limit)
            )
            await c.commit()
        return {"status": "budget_set", "category": category, "limit": monthly_limit}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
async def budget_status(category: str, month: str):
    """
    Check budget status for a category.
    Example month: 2026-05
    """
    try:
        async with aiosqlite.connect(DB_PATH) as c:
            # Get Budget
            cur = await c.execute("SELECT monthly_limit FROM budgets WHERE category=?", (category,))
            budget = await cur.fetchone()

            if not budget:
                return {"error": f"No budget found for {category}"}

            # Get Spent
            cur = await c.execute(
                """
                SELECT COALESCE(SUM(amount),0)
                FROM expenses
                WHERE category=? AND substr(date,1,7)=?
                """,
                (category, month)
            )
            spent = await cur.fetchone()

            return {
                "category": category,
                "month": month,
                "budget": budget[0],
                "spent": spent[0],
                "remaining": budget[0] - spent[0]
            }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
async def spending_insights(start_date: str, end_date: str):
    """Generate overall spending statistics for a date range."""
    try:
        async with aiosqlite.connect(DB_PATH) as c:
            cur = await c.execute(
                """
                SELECT COALESCE(SUM(amount),0), COUNT(*)
                FROM expenses
                WHERE date BETWEEN ? AND ?
                """,
                (start_date, end_date)
            )
            row = await cur.fetchone()
            total, count = row[0], row[1]
            
            avg = total / count if count > 0 else 0

            return {
                "period": f"{start_date} to {end_date}",
                "total_spending": total,
                "transaction_count": count,
                "average_transaction": round(avg, 2)
            }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.resource("expense:///categories", mime_type="application/json")
def categories():
    """Expose available categories to the MCP client as a resource."""
    try:
        with open(CATEGORIES_PATH, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return json.dumps(DEFAULT_CATEGORIES, indent=2)
    except Exception as e:
        return f'{{"error": "Could not load categories: {str(e)}"}}'


if __name__ == "__main__":
    mcp.run(transport="http", host="0.0.0.0", port=8000)