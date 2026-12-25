from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps
from io import BytesIO, StringIO
from pathlib import Path
import csv, secrets
import mysql.connector
import pandas as pd
from PIL import Image, ImageOps, UnidentifiedImageError
from flask import Flask, render_template, request, redirect, url_for, session, flash, Response, abort, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from config import Config
from db import query, execute, connection

app = Flask(__name__)
app.config.from_object(Config)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
EXPENSE = ["Food", "Travel", "Shopping", "Education", "Bills", "Rent", "Health", "Entertainment", "Other"]
INCOME = ["Salary", "Freelance", "Business", "Other"]

def auth(fn):
    @wraps(fn)
    def wrapped(*a, **kw):
        if not session.get("user_id"):
            flash("Please log in to continue.", "info")
            return redirect(url_for("login", next=request.path))
        return fn(*a, **kw)
    return wrapped

def token():
    if "csrf" not in session: session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]

@app.before_request
def csrf_check():
    if request.method == "POST" and (not request.form.get("csrf_token") or not secrets.compare_digest(request.form["csrf_token"], session.get("csrf", ""))):
        abort(400, "Form expired. Refresh and try again.")

@app.context_processor
def context():
    user = query("SELECT id,name,email FROM users WHERE id=%s", (session["user_id"],), True) if session.get("user_id") else None
    if user:
        photo = Path(app.instance_path) / "profile_photos" / f"{user['id']}.webp"
        user["photo_url"] = url_for("profile_photo") if photo.is_file() else None
    return {"current_user": user, "csrf_token": token(), "today": date.today().isoformat()}

def money(v):
    try:
        n = Decimal(v).quantize(Decimal(".01"))
        return n if n > 0 else None
    except (InvalidOperation, TypeError): return None

def cats(kind):
    names = INCOME if kind == "Income" else EXPENSE
    return query("SELECT id,name,type FROM categories WHERE type=%s AND name IN (" + ",".join(["%s"]*len(names)) + ") ORDER BY name", (kind, *names))

def parse_tx(row=None):
    kind=request.form.get("type", (row or {}).get("type", "Expense")); choices=cats(kind) if kind in ("Income","Expense") else []
    cid=request.form.get("category_id", (row or {}).get("category_id", "")); val=money(request.form.get("amount", (row or {}).get("amount", "")))
    desc=request.form.get("description", (row or {}).get("description", "")).strip(); dt=request.form.get("transaction_date", str((row or {}).get("transaction_date", date.today())))
    if not val or not desc or not dt or not any(str(c["id"]) == str(cid) for c in choices):
        flash("Enter a valid amount, description, category and date.", "error"); return None
    return kind, int(cid), val, desc, dt

@app.get("/")
def index(): return redirect(url_for("dashboard") if session.get("user_id") else url_for("login"))

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method=="POST":
        name=request.form.get("name","").strip(); email=request.form.get("email","").strip().lower(); pw=request.form.get("password","")
        if len(name)<2 or "@" not in email or len(pw)<8: flash("Enter a valid name and email; password must have at least 8 characters.", "error")
        else:
            try:
                uid=execute("INSERT INTO users(name,email,password_hash) VALUES(%s,%s,%s)",(name,email,generate_password_hash(pw)))
                session.clear(); session["user_id"]=uid; flash("Your account is ready.", "success"); return redirect(url_for("dashboard"))
            except mysql.connector.IntegrityError: flash("That email is already registered.", "error")
    return render_template("auth.html", mode="register")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        u=query("SELECT * FROM users WHERE email=%s",(request.form.get("email","").strip().lower(),),True)
        if u and check_password_hash(u["password_hash"],request.form.get("password","")):
            remember=request.form.get("remember")=="on"
            session.clear(); session["user_id"]=u["id"]; session.permanent=remember
            if remember: app.permanent_session_lifetime=timedelta(days=30)
            return redirect(request.args.get("next") or url_for("dashboard"))
        flash("Email or password was not recognised.", "error")
    return render_template("auth.html",mode="login")

@app.route("/forgot-password",methods=["GET","POST"])
def forgot():
    if request.method=="POST":
        u=query("SELECT id FROM users WHERE email=%s",(request.form.get("email","").strip().lower(),),True)
        if u:
            raw=secrets.token_urlsafe(32); execute("INSERT INTO password_resets(user_id,token_hash,expires_at) VALUES(%s,%s,DATE_ADD(UTC_TIMESTAMP(),INTERVAL 1 HOUR))",(u["id"],generate_password_hash(raw)))
            flash("Development reset link: "+url_for("reset_password",token=raw,_external=True),"success")
        else: flash("If the account exists, reset instructions are ready.","success")
        return redirect(url_for("forgot"))
    return render_template("auth.html",mode="forgot")

@app.route("/reset-password/<token>",methods=["GET","POST"])
def reset_password(token):
    resets=query("SELECT * FROM password_resets WHERE used_at IS NULL AND expires_at>UTC_TIMESTAMP() ORDER BY id DESC")
    row=next((r for r in resets if check_password_hash(r["token_hash"],token)),None)
    if not row: abort(404)
    if request.method=="POST":
        pw=request.form.get("password","")
        if len(pw)<8 or pw!=request.form.get("confirm_password"): flash("Passwords must match and contain at least 8 characters.","error")
        else:
            execute("UPDATE users SET password_hash=%s WHERE id=%s",(generate_password_hash(pw),row["user_id"]))
            execute("UPDATE password_resets SET used_at=UTC_TIMESTAMP() WHERE id=%s",(row["id"],)); flash("Password changed. Log in with your new password.","success"); return redirect(url_for("login"))
    return render_template("auth.html",mode="reset")

@app.post("/logout")
@auth
def logout(): session.clear(); flash("You are logged out.","success"); return redirect(url_for("login"))

@app.get("/dashboard")
@auth
def dashboard():
    uid=session["user_id"]; rows=query("SELECT t.*,c.name category FROM transactions t JOIN categories c ON c.id=t.category_id WHERE t.user_id=%s ORDER BY t.transaction_date DESC,t.id DESC",(uid,))
    df=pd.DataFrame(rows); today=date.today(); start=today.replace(day=1); prev_start=(start-timedelta(days=1)).replace(day=1)
    if df.empty: cur=prev=df; labels=[]; vals=[]; trend_labels=[]; inc=[]; exp=[]
    else:
        dates=pd.to_datetime(df.transaction_date).dt.date; cur=df[dates>=start]; prev=df[(dates>=prev_start)&(dates<start)]
        spend=cur[cur.type=="Expense"].groupby("category").amount.sum().sort_values(ascending=False); labels=list(spend.index); vals=[float(v) for v in spend.values]
        df["month"]=pd.to_datetime(df.transaction_date).dt.strftime("%b %y"); pivot=df.groupby(["month","type"]).amount.sum().unstack(fill_value=0).tail(6); trend_labels=list(pivot.index); inc=[float(v) for v in pivot.get("Income",pd.Series(0,index=pivot.index))]; exp=[float(v) for v in pivot.get("Expense",pd.Series(0,index=pivot.index))]
    total=lambda f,t: float(f.loc[f.type==t,"amount"].sum()) if not f.empty else 0
    b=query("SELECT amount FROM budgets WHERE user_id=%s AND category_id IS NULL AND month_start=%s",(uid,start),True)
    recurring_rows=query("SELECT r.*,c.name category FROM recurring_transactions r JOIN categories c ON c.id=r.category_id WHERE r.user_id=%s AND r.active=1 ORDER BY r.next_due LIMIT 5",(uid,))
    return render_template("dashboard.html",income=total(cur,"Income"),expense=total(cur,"Expense"),savings=total(cur,"Income")-total(cur,"Expense"),budget=float(b["amount"]) if b else 0,rows=rows[:6],recurring=recurring_rows,labels=labels,values=vals,trend_labels=trend_labels,inc=inc,exp=exp)

@app.get("/transactions")
@auth
def transactions():
    sql="SELECT t.*,c.name category FROM transactions t JOIN categories c ON c.id=t.category_id WHERE t.user_id=%s"; p=[session["user_id"]]
    q=request.args.get("q","").strip(); typ=request.args.get("type",""); cat=request.args.get("category",""); f=request.args.get("from",""); to=request.args.get("to","")
    if q: sql+=" AND (t.description LIKE %s OR c.name LIKE %s)"; p += [f"%{q}%",f"%{q}%"]
    if typ in ("Income","Expense"): sql+=" AND t.type=%s"; p.append(typ)
    if cat.isdigit(): sql+=" AND t.category_id=%s"; p.append(int(cat))
    if f: sql+=" AND t.transaction_date>=%s"; p.append(f)
    if to: sql+=" AND t.transaction_date<=%s"; p.append(to)
    sql+=" ORDER BY "+("t.amount" if request.args.get("sort")=="amount" else "t.transaction_date")+(" ASC" if request.args.get("order")=="asc" else " DESC")
    rows=query(sql,tuple(p)); page=max(1,int(request.args.get("page",1))); per=12
    return render_template("transactions.html",rows=rows[(page-1)*per:page*per],page=page,pages=max(1,(len(rows)+per-1)//per),categories=query("SELECT id,name,type FROM categories ORDER BY type,name"),filters=request.args)

@app.route("/transactions/add",methods=["GET","POST"])
@auth
def add_transaction():
    kind=request.args.get("type","Expense")
    if request.method=="POST":
        data=parse_tx()
        if data:
            kind, category_id, value, description, tx_date = data
            execute("INSERT INTO transactions(user_id,category_id,type,amount,description,transaction_date) VALUES(%s,%s,%s,%s,%s,%s)",(session["user_id"],category_id,kind,value,description,tx_date))
            flash("Transaction saved.","success")
            return redirect(url_for("transactions"))
        kind=request.form.get("type","Expense")
    return render_template("transaction_form.html",row=None,kind=kind,categories=cats(kind))

@app.route("/transactions/edit/<int:tid>",methods=["GET","POST"])
@auth
def edit_transaction(tid):
    row=query("SELECT * FROM transactions WHERE id=%s AND user_id=%s",(tid,session["user_id"]),True)
    if not row: abort(404)
    if request.method=="POST":
        data=parse_tx(row)
        if data: execute("UPDATE transactions SET type=%s,category_id=%s,amount=%s,description=%s,transaction_date=%s WHERE id=%s AND user_id=%s",(*data,tid,session["user_id"])); flash("Transaction updated.","success"); return redirect(url_for("transactions"))
        row.update(request.form)
    kind=request.form.get("type",row["type"]) if request.method=="POST" else row["type"]
    return render_template("transaction_form.html",row=row,kind=kind,categories=cats(kind))

@app.post("/transactions/delete/<int:tid>")
@auth
def delete_transaction(tid): execute("DELETE FROM transactions WHERE id=%s AND user_id=%s",(tid,session["user_id"])); flash("Transaction deleted.","success"); return redirect(url_for("transactions"))

@app.route("/budgets",methods=["GET","POST"])
@auth
def budgets():
    uid=session["user_id"]; month=date.today().replace(day=1)
    if request.method=="POST":
        cid=request.form.get("category_id") or None; amount_value=money(request.form.get("amount")); m=request.form.get("month_start")
        if not amount_value or not m: flash("Enter a valid amount and month.","error")
        else:
            try: execute("INSERT INTO budgets(user_id,category_id,month_start,amount) VALUES(%s,%s,%s,%s)",(uid,cid,m,amount_value)); flash("Budget saved.","success")
            except mysql.connector.IntegrityError: flash("That budget already exists for this month.","error")
        return redirect(url_for("budgets"))
    rows=query("SELECT b.*,c.name category,COALESCE(SUM(t.amount),0) spent FROM budgets b LEFT JOIN categories c ON c.id=b.category_id LEFT JOIN transactions t ON t.user_id=b.user_id AND (b.category_id IS NULL OR t.category_id=b.category_id) AND t.type='Expense' AND t.transaction_date>=b.month_start AND t.transaction_date<DATE_ADD(b.month_start,INTERVAL 1 MONTH) WHERE b.user_id=%s AND b.month_start=%s GROUP BY b.id,c.name",(uid,month))
    for r in rows: r["percent"]=min(100,round(float(r["spent"])/float(r["amount"])*100)) if r["amount"] else 0
    return render_template("budgets.html",rows=rows,categories=cats("Expense"),month=month.isoformat())

@app.post("/budgets/delete/<int:bid>")
@auth
def delete_budget(bid): execute("DELETE FROM budgets WHERE id=%s AND user_id=%s",(bid,session["user_id"])); flash("Budget deleted.","success"); return redirect(url_for("budgets"))

@app.route("/budgets/edit/<int:bid>",methods=["GET","POST"])
@auth
def edit_budget(bid):
    row=query("SELECT * FROM budgets WHERE id=%s AND user_id=%s",(bid,session["user_id"]),True)
    if not row: abort(404)
    if request.method=="POST":
        val=money(request.form.get("amount")); month=request.form.get("month_start"); category=request.form.get("category_id") or None
        if not val or not month: flash("Enter a valid month and amount.","error")
        else:
            try:
                execute("UPDATE budgets SET category_id=%s,month_start=%s,amount=%s WHERE id=%s AND user_id=%s",(category,month,val,bid,session["user_id"]))
                flash("Budget updated.","success"); return redirect(url_for("budgets"))
            except mysql.connector.IntegrityError: flash("A budget already exists for that category and month.","error")
    return render_template("budget_edit.html",row=row,categories=cats("Expense"))

@app.route("/recurring",methods=["GET","POST"])
@auth
def recurring():
    uid=session["user_id"]
    if request.method=="POST":
        typ=request.form.get("type"); choices=cats(typ) if typ in ("Income","Expense") else []; cid=request.form.get("category_id"); val=money(request.form.get("amount")); desc=request.form.get("description","").strip(); freq=request.form.get("frequency"); due=request.form.get("next_due")
        if not val or not desc or not due or freq not in ("Weekly","Monthly","Yearly") or not any(str(c["id"])==str(cid) for c in choices): flash("Complete all recurring fields.","error")
        else: execute("INSERT INTO recurring_transactions(user_id,category_id,type,amount,description,frequency,next_due,active) VALUES(%s,%s,%s,%s,%s,%s,%s,1)",(uid,cid,typ,val,desc,freq,due)); flash("Recurring item added.","success")
        return redirect(url_for("recurring"))
    rows=query("SELECT r.*,c.name category FROM recurring_transactions r JOIN categories c ON c.id=r.category_id WHERE r.user_id=%s ORDER BY r.active DESC,r.next_due",(uid,))
    return render_template("recurring.html",rows=rows,categories=cats("Expense")+cats("Income"))

@app.post("/recurring/process-due")
@auth
def process_due():
    uid=session["user_id"]; today=date.today(); count=0
    with connection() as conn:
        cur=conn.cursor(dictionary=True); cur.execute("SELECT * FROM recurring_transactions WHERE user_id=%s AND active=1 AND next_due<=%s FOR UPDATE",(uid,today)); due=cur.fetchall()
        for r in due:
            cur.execute("INSERT INTO transactions(user_id,category_id,type,amount,description,transaction_date,recurring_transaction_id) VALUES(%s,%s,%s,%s,%s,%s,%s)",(uid,r["category_id"],r["type"],r["amount"],r["description"],r["next_due"],r["id"]))
            d=r["next_due"]
            if r["frequency"]=="Weekly": d+=timedelta(days=7)
            elif r["frequency"]=="Yearly": d=d.replace(year=d.year+1)
            else: d=(d.replace(day=1)+timedelta(days=32)).replace(day=min(d.day,28))
            cur.execute("UPDATE recurring_transactions SET last_processed_at=UTC_TIMESTAMP(),next_due=%s WHERE id=%s AND next_due=%s",(d,r["id"],r["next_due"])); count+=1
        conn.commit(); cur.close()
    flash(f"Processed {count} due item(s).","success"); return redirect(url_for("recurring"))

@app.post("/recurring/<int:rid>/toggle")
@auth
def recurring_toggle(rid): execute("UPDATE recurring_transactions SET active=NOT active WHERE id=%s AND user_id=%s",(rid,session["user_id"])); return redirect(url_for("recurring"))

@app.route("/recurring/edit/<int:rid>",methods=["GET","POST"])
@auth
def recurring_edit(rid):
    row=query("SELECT * FROM recurring_transactions WHERE id=%s AND user_id=%s",(rid,session["user_id"]),True)
    if not row: abort(404)
    if request.method=="POST":
        typ=request.form.get("type"); choices=cats(typ) if typ in ("Income","Expense") else []; cid=request.form.get("category_id"); val=money(request.form.get("amount")); desc=request.form.get("description","").strip(); freq=request.form.get("frequency"); due=request.form.get("next_due")
        if not val or not desc or not due or freq not in ("Weekly","Monthly","Yearly") or not any(str(c["id"])==str(cid) for c in choices): flash("Complete all recurring fields.","error")
        else:
            execute("UPDATE recurring_transactions SET category_id=%s,type=%s,amount=%s,description=%s,frequency=%s,next_due=%s WHERE id=%s AND user_id=%s",(cid,typ,val,desc,freq,due,rid,session["user_id"]))
            flash("Recurring item updated.","success"); return redirect(url_for("recurring"))
    return render_template("recurring_edit.html",row=row,categories=cats("Expense")+cats("Income"))

@app.post("/recurring/<int:rid>/delete")
@auth
def recurring_delete(rid): execute("DELETE FROM recurring_transactions WHERE id=%s AND user_id=%s",(rid,session["user_id"])); return redirect(url_for("recurring"))

@app.get("/reports")
@auth
def reports():
    end=date.today(); start=end.replace(day=1); preset=request.args.get("range","6m")
    if preset=="previous": start=(start-timedelta(days=1)).replace(day=1); end=start+timedelta(days=31)
    elif preset=="3m": start=(start-timedelta(days=60)).replace(day=1)
    elif preset=="6m": start=(start-timedelta(days=150)).replace(day=1)
    elif preset=="year": start=end.replace(month=1,day=1)
    elif preset=="custom": start=request.args.get("from",start.isoformat()); end=request.args.get("to",end.isoformat())
    rows=query("SELECT t.*,c.name category FROM transactions t JOIN categories c ON c.id=t.category_id WHERE t.user_id=%s AND t.transaction_date BETWEEN %s AND %s ORDER BY t.transaction_date",(session["user_id"],start,end))
    df=pd.DataFrame(rows)
    if df.empty: labels=[]; inc=[]; exp=[]; categories=[]; vals=[]; highest="No spending yet"
    else:
        df["month"]=pd.to_datetime(df.transaction_date).dt.strftime("%b %Y"); piv=df.pivot_table(index="month",columns="type",values="amount",aggfunc="sum",fill_value=0)
        labels=list(piv.index); inc=[float(x) for x in piv.get("Income",pd.Series(0,index=piv.index))]; exp=[float(x) for x in piv.get("Expense",pd.Series(0,index=piv.index))]
        spend=df[df.type=="Expense"].groupby("category").amount.sum().sort_values(ascending=False); categories=list(spend.index); vals=[float(x) for x in spend.values]; highest=categories[0] if categories else "No spending yet"
    return render_template("reports.html",labels=labels,inc=inc,exp=exp,categories=categories,values=vals,highest=highest,range=preset,count=len(rows))

@app.get("/reports/export")
@auth
def export():
    rows=query("SELECT t.transaction_date,t.type,c.name category,t.description,t.amount FROM transactions t JOIN categories c ON c.id=t.category_id WHERE t.user_id=%s ORDER BY t.transaction_date DESC",(session["user_id"],))
    out=StringIO(); w=csv.writer(out); w.writerow(["Date","Type","Category","Description","Amount"])
    for r in rows: w.writerow([r["transaction_date"],r["type"],r["category"],r["description"],r["amount"]])
    return Response("\ufeff"+out.getvalue(),mimetype="text/csv",headers={"Content-Disposition":"attachment; filename=finsight-transactions.csv"})

@app.route("/profile",methods=["GET","POST"])
@auth
def profile():
    uid=session["user_id"]
    if request.method=="POST":
        name=request.form.get("name","").strip(); email=request.form.get("email","").strip().lower()
        if len(name)<2 or "@" not in email: flash("Enter a valid name and email.","error")
        else:
            try: execute("UPDATE users SET name=%s,email=%s WHERE id=%s",(name,email,uid)); flash("Profile updated.","success")
            except mysql.connector.IntegrityError: flash("Email is already used.","error")
        photo=request.files.get("profile_photo")
        if photo and photo.filename:
            payload=photo.read(4*1024*1024+1)
            if len(payload)>4*1024*1024:
                flash("Choose an image smaller than 4 MB.","error")
            else:
                try:
                    image=Image.open(BytesIO(payload)); image=ImageOps.exif_transpose(image); image.load()
                    if image.width>6000 or image.height>6000: raise ValueError("Image dimensions are too large.")
                    image.thumbnail((512,512))
                    if image.mode not in ("RGB","RGBA"): image=image.convert("RGBA" if "A" in image.getbands() else "RGB")
                    folder=Path(app.instance_path)/"profile_photos"; folder.mkdir(parents=True,exist_ok=True)
                    image.save(folder/f"{uid}.webp",format="WEBP",quality=86,method=6)
                    flash("Profile photo updated.","success")
                except (UnidentifiedImageError, OSError, ValueError):
                    flash("Choose a valid JPG, PNG, GIF or WebP image.","error")
        return redirect(url_for("profile"))
    user=query("SELECT name,email FROM users WHERE id=%s",(uid,),True)
    user["photo_url"]=url_for("profile_photo") if (Path(app.instance_path)/"profile_photos"/f"{uid}.webp").is_file() else None
    return render_template("profile.html",user=user)

@app.get("/profile/photo")
@auth
def profile_photo():
    folder=Path(app.instance_path)/"profile_photos"
    filename=f"{session['user_id']}.webp"
    if not (folder/filename).is_file(): abort(404)
    return send_from_directory(folder,filename,mimetype="image/webp",max_age=0)

@app.route("/change-password",methods=["GET","POST"])
@auth
def change_password():
    if request.method=="POST":
        u=query("SELECT password_hash FROM users WHERE id=%s",(session["user_id"],),True); pw=request.form.get("password","")
        if not check_password_hash(u["password_hash"],request.form.get("current_password","")): flash("Current password is incorrect.","error")
        elif len(pw)<8 or pw!=request.form.get("confirm_password"): flash("New passwords must match and have 8 characters.","error")
        else: execute("UPDATE users SET password_hash=%s WHERE id=%s",(generate_password_hash(pw),session["user_id"])); flash("Password changed.","success"); return redirect(url_for("profile"))
    return render_template("password.html")

@app.route("/settings",methods=["GET","POST"])
@auth
def settings():
    uid=session["user_id"]
    if request.method=="POST":
        for key in ("budget_alerts","recurring_reminders","monthly_summary"): execute("INSERT INTO notification_preferences(user_id,preference,enabled) VALUES(%s,%s,%s) ON DUPLICATE KEY UPDATE enabled=VALUES(enabled)",(uid,key,int(key in request.form)))
        flash("Preferences saved.","success"); return redirect(url_for("settings"))
    data=query("SELECT preference,enabled FROM notification_preferences WHERE user_id=%s",(uid,))
    return render_template("settings.html",prefs={r["preference"]:bool(r["enabled"]) for r in data})

@app.errorhandler(mysql.connector.Error)
def db_error(error):
    app.logger.exception("Database operation failed")
    return render_template("error.html"),503

if __name__=="__main__": app.run(debug=__import__("os").getenv("FLASK_DEBUG")=="1")
