import math
import requests
from django.conf import settings
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from .models import FuelStation
from .serializers import FuelStationSerializer

#  State bounding boxes (min_lon, min_lat, max_lon, max_lat) 
STATE_BOUNDS = {
    'AL': (-88.47, 30.14, -84.89, 35.01), 'AZ': (-114.82, 31.33, -109.04, 37.00),
    'AR': (-94.62, 33.00, -89.64, 36.50), 'CA': (-124.41, 32.53, -114.13, 42.01),
    'CO': (-109.06, 36.99, -102.04, 41.00), 'CT': (-73.73, 40.99, -71.79, 42.05),
    'DE': (-75.79, 38.45, -75.05, 39.84), 'FL': (-87.63, 24.52, -80.03, 31.00),
    'GA': (-85.61, 30.36, -80.84, 35.00), 'ID': (-117.24, 41.99, -111.04, 49.00),
    'IL': (-91.51, 36.97, -87.02, 42.51), 'IN': (-88.10, 37.77, -84.78, 41.76),
    'IA': (-96.64, 40.38, -90.14, 43.50), 'KS': (-102.05, 36.99, -94.59, 40.00),
    'KY': (-89.57, 36.50, -81.96, 39.15), 'LA': (-94.04, 28.93, -88.82, 33.02),
    'ME': (-71.08, 43.06, -66.95, 47.46), 'MD': (-79.49, 37.89, -75.05, 39.72),
    'MA': (-73.51, 41.24, -69.93, 42.89), 'MI': (-90.42, 41.70, -82.41, 48.19),
    'MN': (-97.24, 43.50, -89.49, 49.38), 'MS': (-91.65, 30.17, -88.10, 35.01),
    'MO': (-95.77, 35.99, -89.10, 40.61), 'MT': (-116.05, 44.36, -104.04, 49.00),
    'NE': (-104.05, 40.00, -95.31, 43.00), 'NV': (-120.01, 35.00, -114.04, 42.00),
    'NH': (-72.56, 42.70, -70.70, 45.31), 'NJ': (-75.56, 38.93, -73.89, 41.36),
    'NM': (-109.05, 31.33, -103.00, 37.00), 'NY': (-79.76, 40.50, -71.86, 45.02),
    'NC': (-84.32, 33.84, -75.46, 36.59), 'ND': (-104.05, 45.94, -96.55, 49.00),
    'OH': (-84.82, 38.40, -80.52, 41.98), 'OK': (-103.00, 33.62, -94.43, 37.00),
    'OR': (-124.57, 41.99, -116.46, 46.26), 'PA': (-80.52, 39.72, -74.69, 42.27),
    'RI': (-71.91, 41.15, -71.12, 42.02), 'SC': (-83.35, 32.05, -78.54, 35.22),
    'SD': (-104.06, 42.48, -96.44, 45.95), 'TN': (-90.31, 34.98, -81.65, 36.68),
    'TX': (-106.65, 25.84, -93.51, 36.50), 'UT': (-114.05, 36.99, -109.04, 42.00),
    'VT': (-73.44, 42.73, -71.50, 45.02), 'VA': (-83.68, 36.54, -75.24, 39.47),
    'WA': (-124.73, 45.54, -116.92, 49.00), 'WV': (-82.64, 37.20, -77.72, 40.64),
    'WI': (-92.89, 42.49, -86.25, 47.08), 'WY': (-111.06, 40.99, -104.05, 45.01),
    'DC': (-77.12, 38.79, -76.91, 38.99),
}


def haversine_miles(lat1, lon1, lat2, lon2):
    R = 3958.8
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlambda/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def geocode_location(place_name):
    url = "https://api.openrouteservice.org/geocode/search"
    params = {
        "api_key": settings.ORS_API_KEY,
        "text": place_name,
        "boundary.country": "US",
        "size": 1,
    }
    resp = requests.get(url, params=params, timeout=10)
    resp.raise_for_status()
    features = resp.json().get("features", [])
    if not features:
        raise ValueError(f"Could not geocode: {place_name}")
    coords = features[0]["geometry"]["coordinates"]
    return coords[1], coords[0]  # (lat, lon)


def get_route(start_coords, end_coords):
    url = "https://api.openrouteservice.org/v2/directions/driving-car/geojson"
    headers = {
        "Authorization": settings.ORS_API_KEY,
        "Content-Type": "application/json",
    }
    body = {
        "coordinates": [
            [start_coords[1], start_coords[0]],
            [end_coords[1], end_coords[0]],
        ]
    }
    resp = requests.post(url, json=body, headers=headers, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    feature = data["features"][0]
    geometry = feature["geometry"]["coordinates"]  # list of [lon, lat]
    distance_miles = feature["properties"]["summary"]["distance"] / 1609.34
    return geometry, distance_miles


def coords_to_state(lat, lon):
    """Return the US state abbreviation for a given lat/lon, or None."""
    for state, (min_lon, min_lat, max_lon, max_lat) in STATE_BOUNDS.items():
        if min_lon <= lon <= max_lon and min_lat <= lat <= max_lat:
            return state
    return None


def get_refuel_segments(geometry, total_miles, max_range=500, refuel_at=450):
    """
    Walk the route and collect:
    - The lat/lon at each refuel point (~every 450 miles)
    - The set of states passed through in each segment
    Returns list of dicts: {lat, lon, states_in_segment}
    """
    segments = []
    accumulated = 0.0
    seg_start_idx = 0
    prev = geometry[0]

    for i, coord in enumerate(geometry[1:], 1):
        seg_miles = haversine_miles(prev[1], prev[0], coord[1], coord[0])
        accumulated += seg_miles

        if accumulated >= refuel_at:
            # Collect states for this segment
            states = set()
            for c in geometry[seg_start_idx:i+1]:
                s = coords_to_state(c[1], c[0])
                if s:
                    states.add(s)

            segments.append({
                'lat': coord[1],
                'lon': coord[0],
                'states': states,
                'miles_into_route': accumulated,
            })
            seg_start_idx = i
            accumulated = 0.0

        prev = coord

    return segments


def find_cheapest_station_in_states(states):
    """Return the cheapest FuelStation whose state is in the given set."""
    if not states:
        return None
    return FuelStation.objects.filter(state__in=states).order_by('retail_price').first()


# Main view 

class RouteView(APIView):
    MPG = 10
    MAX_RANGE = 500
    REFUEL_AT = 450

    def post(self, request):
        start_name = request.data.get("start", "").strip()
        end_name   = request.data.get("end", "").strip()

        if not start_name or not end_name:
            return Response(
                {"error": "Both 'start' and 'end' are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            # 1. Geocode
            start_coords = geocode_location(start_name)
            end_coords   = geocode_location(end_name)

            # 2. Get full route (1 API call)
            geometry, total_miles = get_route(start_coords, end_coords)

            # 3. Find refuel segments
            segments = get_refuel_segments(geometry, total_miles,
                                           self.MAX_RANGE, self.REFUEL_AT)

            # 4. find cheapest station in states passed through
            stops = []
            seen_ids = set()

            for seg in segments:
                station = find_cheapest_station_in_states(seg['states'])
                if station and station.id not in seen_ids:
                    seen_ids.add(station.id)
                    stops.append(station)

            # 5. Calculate cost
            total_gallons = total_miles / self.MPG

            if stops:
                avg_price = sum(s.retail_price for s in stops) / len(stops)
            else:
                cheapest = FuelStation.objects.order_by('retail_price').first()
                avg_price = cheapest.retail_price if cheapest else 3.50

            total_fuel_cost = round(total_gallons * avg_price, 2)

            # 6. Thin the geometry for a clean response (every 5th point)
            route_coords = [
                {"lat": c[1], "lon": c[0]} for c in geometry[::5]
            ]

            return Response({
                "start": start_name,
                "end": end_name,
                "total_distance_miles": round(total_miles, 1),
                "total_fuel_cost_usd": total_fuel_cost,
                "total_gallons_used": round(total_gallons, 2),
                "fuel_stops_count": len(stops),
                "fuel_stops": FuelStationSerializer(stops, many=True).data,
                "route_geometry": route_coords,
                "summary": (
                    f"{len(stops)} fuel stop(s) along {round(total_miles,0):.0f} miles. "
                    f"Estimated cost: ${total_fuel_cost} "
                    f"at ~${avg_price:.3f}/gal average."
                )
            })

        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except requests.HTTPError as e:
            return Response({"error": f"Routing API error: {e.response.text}"},
                            status=status.HTTP_502_BAD_GATEWAY)
        except Exception as e:
            return Response({"error": f"Unexpected error: {str(e)}"},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)