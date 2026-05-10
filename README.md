# Fuel Route Planner API

A Django REST API that plans fuel-efficient road trips across the USA. Given a start and end location, it returns the optimal fuel stops along the route based on price, total fuel cost, and route geometry for map rendering.

## How It Works

1. The start and end locations are geocoded using OpenRouteService
2. A single call to OpenRouteService Directions API returns the full driving route
3. Every ~450 miles along the route, the cheapest nearby fuel station is selected from a local database (preloaded from the provided CSV)
4. Total fuel cost is calculated assuming 10 mpg and a 500 mile max range

This approach minimizes external API calls — typically 2 geocoding calls + 1 directions call = 3 total.

## Tech Stack

- Django 6.0 + Django REST Framework
- SQLite (fuel station data)
- OpenRouteService (free routing API)

## Setup

### 1. Clone and install dependencies
