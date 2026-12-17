#!/bin/sh
# Background traffic for the course lab: the company's people and
# their customers. The business flow itself (orders -> production -> shipping)
# runs inside the apps (services/bizapp); this script is the humans:
#   hq-pc       sales staff: key in B2B orders, look up orders, use the internet
#   customer    internet: consumers and dealers order in the web shop (www, DMZ)
#   factory-pc  production staff: MES screens, production orders in ERP
#   wh-pc       warehouse staff: WMS screens, stock in ERP, carrier tracking
#   mes, wms    servers: nightly-style bulk exports (big transfers)
# Usage (started at deploy): traffic.sh <role>
#
# Intensity is read every loop from /services/traffic/mode (shared by all
# nodes, edit it on the lab host): off | low | normal | heavy
# Failures are logged to /var/log/traffic.log inside each node:
#   docker exec clab-routing-lab-pc-wh1 tail -f /var/log/traffic.log

ROLE="$1"
MODE_FILE=${MODE_FILE:-/services/traffic/mode}
LOG=${LOG:-/var/log/traffic.log}
ERP=${ERP:-erp.corp}; MES=${MES:-mes.corp}; WMS=${WMS:-wms.corp}
CARRIER=${CARRIER:-carrier.example.net}; SUPPLIER=${SUPPLIER:-supplier.example.net}
SHOPWEB=${SHOPWEB:-www.shop.example}   # the public web shop, as customers see it

log() { echo "$(date '+%H:%M:%S') $ROLE $*" >> "$LOG"; }

# HTTP GET with whatever client the image has; 1 = ok, 0 = failed
OK=0; FAIL=0; LAST=$(date +%s)
get() {
  if command -v curl >/dev/null 2>&1; then
    curl -fs -o /dev/null -m 8 "http://$1" && { OK=$((OK+1)); return 0; }
  else
    wget -q -O /dev/null -T 8 "http://$1" && { OK=$((OK+1)); return 0; }
  fi
  FAIL=$((FAIL+1)); log "FAIL http://$1"; return 1
}

# HTTP POST of a JSON body; 1 = ok, 0 = failed
post() {
  if command -v curl >/dev/null 2>&1; then
    curl -fs -o /dev/null -m 8 -H 'Content-Type: application/json' -d "$2" "http://$1" \
      && { OK=$((OK+1)); return 0; }
  else
    wget -q -O /dev/null -T 8 --header 'Content-Type: application/json' --post-data "$2" "http://$1" \
      && { OK=$((OK+1)); return 0; }
  fi
  FAIL=$((FAIL+1)); log "FAIL POST http://$1"; return 1
}

pick() { shift "$(rnd $#)"; echo "$1"; }   # random argument

# one summary line per minute: what the "users" experienced
stats() {
  now=$(date +%s)
  if [ $((now - LAST)) -ge 60 ]; then
    log "stats ok=$OK fail=$FAIL mode=$(mode)"; OK=0; FAIL=0; LAST=$now
  fi
}

# random integer 0..$1-1 (busybox-friendly)
rnd() { echo $(( $(od -An -N2 -tu2 /dev/urandom | tr -d ' ') % $1 )); }

mode() { m=$(cat "$MODE_FILE" 2>/dev/null | tr -d ' \n'); echo "${m:-normal}"; }

# base pause in seconds per mode, plus jitter so graphs look organic
pause() {
  case "$(mode)" in
    off)    sleep 5; return 1 ;;
    low)    sleep $(( 6 + $(rnd 6) )) ;;
    heavy)  sleep 0.$(( 2 + $(rnd 6) )) ;;
    *)      sleep $(( 1 + $(rnd 3) )) ;;
  esac
  return 0
}

# bigger transfers every now and then (more often in heavy mode)
bulk_chance() { [ "$(mode)" = heavy ] && [ "$(rnd 3)" = 0 ] || [ "$(rnd 10)" = 0 ]; }

log "started (mode $(mode))"
while true; do
  stats
  pause || continue
  case "$ROLE" in
    hq-pc)        # sales office: B2B orders from business customers
      get "$ERP/"
      get "$ERP/api/orders"
      [ "$(rnd 20)" = 0 ] && post "$ERP/api/orders" \
        "{\"customer\": \"$(pick Grid-Co Farm-Coop Rail-Inspect Survey-Ltd)\", \"model\": \"$(pick Product-B Product-C Product-B)\", \"qty\": $((1 + $(rnd 4)))}"
      [ "$(rnd 3)" = 0 ] && get "$CARRIER/"
      [ "$(rnd 4)" = 0 ] && get "$SUPPLIER/"
      bulk_chance && get "$CARRIER/bulk/5M.bin"
      ;;
    customer)     # internet: consumers and dealers in the web shop
      get "$SHOPWEB/"
      [ "$(rnd 10)" = 0 ] && post "$SHOPWEB/api/orders" \
        "{\"customer\": \"$(pick Jane John Alex Dealer-North Dealer-South Sam)\", \"model\": \"$(pick Product-A Product-A Product-A Product-B)\", \"qty\": $((1 + $(rnd 2)))}"
      ;;
    factory-pc)   # production staff
      get "$MES/api/production"
      get "$MES/api/machines"
      [ "$(rnd 2)" = 0 ] && get "$ERP/api/orders"
      bulk_chance && get "$ERP/bulk/5M.bin"
      ;;
    wh-pc)        # warehouse staff
      get "$WMS/api/inventory"
      get "$ERP/api/stock"
      [ "$(rnd 4)" = 0 ] && get "$CARRIER/api/track/HD$((1000 + $(rnd 500)))"
      bulk_chance && get "$ERP/bulk/2M.bin"
      ;;
    mes)          # bulk exports Factory -> Warehouse
      bulk_chance && get "$WMS/bulk/2M.bin"
      ;;
    wms)          # bulk exports Warehouse -> HQ (should use the p2p link)
      bulk_chance && get "$ERP/bulk/5M.bin"
      ;;
    *) log "unknown role"; sleep 60 ;;
  esac
done
