import type { FeatureCollection, Polygon } from 'geojson'

const RAD = Math.PI / 180

export interface SubsolarPoint {
  latitude: number
  longitude: number
}

/** Low-precision solar position (roughly 0.5°) is enough for a night-side overview. */
export function subsolarPoint(date: Date): SubsolarPoint {
  const n = date.getTime() / 86_400_000 + 2_440_587.5 - 2_451_545.0
  const meanLongitude = (280.46 + 0.9856474 * n) % 360
  const meanAnomaly = ((357.528 + 0.9856003 * n) % 360) * RAD
  const eclipticLongitude = (meanLongitude + 1.915 * Math.sin(meanAnomaly) + 0.02 * Math.sin(2 * meanAnomaly)) * RAD
  const obliquity = (23.439 - 4e-7 * n) * RAD
  const declination = Math.asin(Math.sin(obliquity) * Math.sin(eclipticLongitude))
  const rightAscension = Math.atan2(Math.cos(obliquity) * Math.sin(eclipticLongitude), Math.cos(eclipticLongitude)) / RAD
  const gmst = (280.46061837 + 360.98564736629 * n) % 360
  return { latitude: declination / RAD, longitude: ((rightAscension - gmst + 540) % 360) - 180 }
}

/** Latitude where the sun sits on the horizon at this longitude, clamped to (-90, 90). */
export function terminatorLatitude(longitude: number, sun: SubsolarPoint): number {
  const hourAngle = (longitude - sun.longitude) * RAD
  const declination = sun.latitude * RAD
  let latitude = Math.atan2(-Math.cos(hourAngle) * Math.cos(declination), Math.sin(declination)) / RAD
  if (latitude > 90) latitude -= 180
  else if (latitude < -90) latitude += 180
  return latitude
}

/** Night hemisphere as one longitude-latitude polygon that reaches the shaded pole. */
export function nightShading(date: Date): FeatureCollection<Polygon> {
  const sun = subsolarPoint(date)
  const terminator: [number, number][] = []
  for (let longitude = -180; longitude <= 180; longitude += 2) {
    terminator.push([longitude, terminatorLatitude(longitude, sun)])
  }
  // 太阳偏北时南极圈一带是黑夜，夜区在终止线以南；反之夜区在终止线以北。
  const ring: [number, number][] = sun.latitude >= 0
    ? [[-180, -90], [180, -90], ...terminator.slice().reverse()]
    : [...terminator, [180, 90], [-180, 90]]
  ring.push(ring[0]!)
  return {
    type: 'FeatureCollection',
    features: [{ type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [ring] } }],
  }
}
