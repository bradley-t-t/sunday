#!/bin/sh
# cube-color.sh — set the ThirdReality cube's RGB indicator LED.
#
# Usage:
#   cube-color.sh <R> <G> <B>     # three values, each 0-255 (clamped)
#   cube-color.sh <name>          # named color (see list below)
#
# Named colors: off, red, green, blue, white, calm, calm-blue,
#               purple, cyan, amber
#
# The stock tr_ledring daemon writes the same files on a voice event, so a color holds until the next one.

LED_DIR=/sys/class/leds

clamp() {
  v="$1"
  case "$v" in
    ''|*[!0-9]*) v=0 ;;
  esac
  [ "$v" -lt 0 ] 2>/dev/null && v=0
  [ "$v" -gt 255 ] 2>/dev/null && v=255
  printf '%s' "$v"
}

write_rgb() {
  r=$(clamp "$1")
  g=$(clamp "$2")
  b=$(clamp "$3")
  printf '%s' "$r" > "$LED_DIR/RGB_R/brightness"
  printf '%s' "$g" > "$LED_DIR/RGB_G/brightness"
  printf '%s' "$b" > "$LED_DIR/RGB_B/brightness"
  echo "RGB set to $r $g $b"
}

usage() {
  cat <<EOF
Usage:
  $0 <R> <G> <B>     three integers 0-255
  $0 <name>          named color

Named colors: off red green blue white calm calm-blue purple cyan amber
EOF
  exit 1
}

case "$#" in
  3) write_rgb "$1" "$2" "$3" ;;
  1)
    name=$(echo "$1" | tr '[:upper:]' '[:lower:]')
    case "$name" in
      off)                 write_rgb 0   0   0   ;;
      red)                 write_rgb 255 0   0   ;;
      green)               write_rgb 0   255 0   ;;
      blue)                write_rgb 0   0   255 ;;
      white)               write_rgb 255 255 255 ;;
      calm|calm-blue|calmblue) write_rgb 0 80 255 ;;
      purple)              write_rgb 180 0   255 ;;
      cyan)                write_rgb 0   255 255 ;;
      amber)               write_rgb 255 140 0   ;;
      *) echo "unknown color: $1" >&2; usage ;;
    esac
    ;;
  *) usage ;;
esac
