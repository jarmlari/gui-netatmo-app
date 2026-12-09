
import os
import patatmo as patatmo
import pandas as pd
import fiona
import geopandas as gpd
import datetime
from shapely.geometry import Polygon
import numpy as np
from time import sleep
from patatmo.api.errors import ApiResponseError

class Stations:

    CHECKPOINT_FILE = 'stations_checkpoint.txt'
    #OUTPUT_CSV_FILE = 'output/List_Netatmo_stations.csv'
    OUTPUT_FILE_START = 'output/stations/List_Netatmo_stations'
    def __init__(self):
        self.shapefile_path = ''
        self.status_message = 'Not fetching currently.'
        self.previous_execution = False
        self.check_for_previous_execution()
        self.create_output_folder()
        self.output_filename = None
        self.stop_sign = True
        self.date_range = None

    def add_date_range(self, start, end, freq):
        print(f"Date range received: start:{start}, end:{end}, freq:{freq}")

    def create_output_folder(self):
        if not os.path.exists("output/stations/"):
            print("output dont exist")
            os.makedirs("output/stations/")
            print("Output folder created.")
        else:
            print("Station output folder already exists. No need to create anything.")

    def get_shapefile_path(self):
        return self.shapefile_path

    def set_shapefile_path(self, path):
        self.shapefile_path = path
        print(f"Shapefile path set: {self.shapefile_path}")

    def start_fetching(self):
        if self.shapefile_path == '':
            self.status_message = 'Please choose a shapefile.'
            return self.status_message
        else:
            # Write the outputfile name based on the time of the start?
            if self.output_filename is None:
                time = datetime.datetime.now()
                time = time.strftime("%Y-%m-%d %H:%M:%S")
                print(f"time: {time}")
                time = time.replace(' ', '_')
                time = time.replace(':','-')
                self.output_filename = self.OUTPUT_FILE_START + '_' + time + '.csv'
                print(f"Output filename: {self.output_filename}")
            self.stop_sign = False
            self.status_message = 'Fetching stations in progress.'
            val = self.fetch_stations()
            print(f'Return value from the retrieval loop: {val}')
            return val

    def stop_fetching(self):
        self.previous_execution = True
        self.stop_sign = True

    def is_currently_executing(self):
        return not self.stop_sign

    def previous_execution_exists(self):
        return self.previous_execution

    def destroy_output_file(self):
        print("Deleting the unfinished output file.")
        if self.output_filename is not None:
            if os.path.exists(self.output_filename):
                os.remove(self.output_filename)

    def reset_checkpoint(self):
        cp_exists = os.path.exists(self.CHECKPOINT_FILE)
        if cp_exists:
            open(self.CHECKPOINT_FILE, 'w').close()
            self.shapefile_path = ''
            self.output_filename = None
            self.previous_execution = False

    def check_for_previous_execution(self):
        exists = os.path.exists(self.CHECKPOINT_FILE)
        if exists:
            f = open(self.CHECKPOINT_FILE)
            line1 = f.readline()
            f.close()
            if len(line1) == 0:
                print("New execution.")
                self.previous_execution = False
            else:
                print("Previous execution exists.")
                self.previous_execution = True
                # Read the shapefile path value here from the checkpoint and set
                # it to the class variable.
                with open(self.CHECKPOINT_FILE) as f:
                    lines = f.readlines()
                    self.shapefile_path = lines[2].strip()
                    self.output_filename = lines[3].strip()
        if not exists:
            f = open(self.CHECKPOINT_FILE, 'x')
            f.close()
            print("New execution, creating checkpoint file.")
            self.previous_execution = False

    def fetch_stations(self):
        from netatmo_auth_app import OAuth2Token
        token = OAuth2Token.from_file()
        if token.expired:
            token.refresh()
        client = patatmo.api.client.NetatmoClient()
        client.authentication.tokens = {'access_token': token.access_token,
                                        'refresh_token': token.refresh_token}

        shp = gpd.read_file(self.shapefile_path)
        print(f'The crs of the read shapefile: {shp.crs}')

        enwl = shp.dissolve()
        enwl = enwl.to_crs('epsg:4326')
        ## Define boundaries of the box in which data will be gathered.
        llon, llat, ulon, ulat = enwl.geometry.bounds.values.squeeze()
        ## The Netatmo API automaticly lowers the amount of stations one can access on large scales
        ## According to colleagues in Germany, moving windows, or tiles, of 0.2°*0.2° permit the acquisition of all stations
        lon_tiles = np.append(np.around(np.arange(llon, ulon, 0.2), decimals=2),
                              np.array(ulon))
        lat_tiles = np.append(np.around(np.arange(llat, ulat, 0.2), decimals=2),
                              np.array(ulat))
        list_all_stations = pd.DataFrame(
            columns=['Lon', 'Lat', 'ID', 'moduleID', 'index'])

        f = open(self.CHECKPOINT_FILE)
        line1 = f.readline()
        line2 = f.readline()
        f.close()

        if len(line1) == 0:
            print('No previous execution info. Starting from the beginning.')
            startx = 0
            starty = 0
        else:
            print('Starting from where the last execution stopped.')
            startx = int(line1)
            starty = int(line2)

        station_file_exists = os.path.isfile(self.output_filename)
        for x in range(startx, len(lon_tiles) - 1):
            print("X iteration.")
            for y in range(starty, len(lat_tiles) - 1):
                if self.stop_sign:
                    print("Stop sign received. Stopping.")
                    # Write checkpoint and quit.
                    list_all_stations.to_csv(self.output_filename,
                                             mode='a',
                                             header=not station_file_exists)
                    with open(self.CHECKPOINT_FILE, "w") as f:
                        f.write(f"{x}\n")
                        f.write(f"{y}\n")
                        f.write(f"{self.shapefile_path}\n")
                        f.write(f"{self.output_filename}")
                    return 'Dowloading stopped.'
                starty = 0
                ### Create a georeferenced polygon of the tile.
                poly = Polygon(
                    zip([lon_tiles[x + 1], lon_tiles[x + 1], lon_tiles[x],
                         lon_tiles[x]],
                        [lat_tiles[y + 1], lat_tiles[y], lat_tiles[y],
                         lat_tiles[y + 1]]))
                p = gpd.GeoDataFrame(data=['tile'], geometry=[poly],
                                     crs=enwl.crs)
                ### Check if the tile overlays the UK borders, if not continue loop
                ### Avoids increasing unnecessarily the number of requests to Netatmo server
                if gpd.overlay(enwl, p, how='intersection').empty:
                    print('Tile not over land!')
                    continue

                region = {
                    "lat_ne": lat_tiles[y + 1],
                    "lat_sw": lat_tiles[y],
                    "lon_ne": lon_tiles[x + 1],
                    "lon_sw": lon_tiles[x],
                }
                max_retries = 20
                retries = 0
                while True:
                    try:
                        # issue the API request
                        output = client.Getpublicdata(region=region, filter=True)
                        break
                    except ApiResponseError as e:
                        # Try to check if the download loop is stuck
                        retries += 1
                        if retries > max_retries:
                            list_all_stations.to_csv(self.output_filename,
                                                     mode='a',
                                                     header=not station_file_exists)
                            with open(self.CHECKPOINT_FILE, "w") as f:
                                f.write(f"{x}\n")
                                f.write(f"{y}\n")
                                f.write(f"{self.shapefile_path}\n")
                                f.write(f"{self.output_filename}")
                            self.stop_sign = True
                            return "The API is returning only errors for some reason, stopping the download."

                        # Handle different errors accordingly.
                        if "Service temporarily unavailable" in str(e):
                            print("Service unavailable exception, sleeping for 15s.")
                            sleep(15)
                            continue
                        elif "Request to the backend service timed out" in str(e):
                            print("Request timed out, sleeping for 30s")
                            sleep(30)
                            continue
                        elif "API limit exceeded" in str(e):
                            # Should we implement some status message system to tell
                            # the user if the program is sleeping?
                            print("API limit exceeded. Going to sleep.")
                            sleep(1000)
                            continue
                        elif "Access token expired" in str(e):
                            print("Expired token, trying to refresh.")
                            token.refresh()
                            newtoken = OAuth2Token.from_file()
                            client.authentication.tokens = {
                                'access_token': newtoken.access_token,
                                'refresh_token': newtoken.refresh_token
                            }
                            sleep(5)
                            continue
                        else:
                            print("Unknown ApiResponseError: ", e)
                            print("Exception type/name: ", type(e).__name__)
                            list_all_stations.to_csv(self.output_filename,
                                                     mode='a',
                                                     header=not station_file_exists)
                            with open(self.CHECKPOINT_FILE, "w") as f:
                                f.write(f"{x}\n")
                                f.write(f"{y}\n")
                                f.write(f"{self.shapefile_path}\n")
                                f.write(f"{self.output_filename}")
                            self.stop_sign = True
                            return ('The execution ran into an unexpected exception,'
                                    ' stopping the download.')

                    except Exception as e:
                        print("Unexpected exception caught: ", e)
                        print("----")
                        print("Exception type/name: ", type(e).__name__)
                        print("----")
                        list_all_stations.to_csv(self.output_filename,
                                                 mode='a',
                                                 header=not station_file_exists)

                        with open(self.CHECKPOINT_FILE, "w") as f:
                            f.write(f"{x}\n")
                            f.write(f"{y}\n")
                            f.write(f"{self.shapefile_path}\n")
                            f.write(f"{self.output_filename}")
                        self.stop_sign = True
                        return ('The execution ran into an unexpected exception,'
                                ' stopping the download.')

                ### Acquiring the names and places of all stations available in the domain
                stations = output.response["body"]
                ### If there are no stations in the tile jump to the next loop step
                if len(stations) == 0:
                    print('No stations in this tile...')
                    # sleep(1)
                    continue

                df = pd.DataFrame(
                    columns=['Lon', 'Lat', 'ID', 'moduleID', 'index'])
                for i in range(0, len(stations)):
                    ### Check if the station records temperature:
                    list_var = []
                    for key, value in stations[i]["measures"].items():
                        if value.get('type') is None:
                            continue
                        [list_var.append(v) for v in value.get('type')]
                    if 'temperature' in list_var:
                        lon = stations[i]["place"]["location"][0]
                        lat = stations[i]["place"]["location"][1]
                        device = stations[i]["_id"]
                        module_id = tuple(stations[i]["measures"].keys())[0]
                        new = pd.DataFrame(
                            np.array([[lon, lat, device, module_id]]),
                            columns=['Lon', 'Lat', 'ID', 'moduleID'])

                        df.loc[i, :] = np.array(
                            [[lon, lat, device, module_id, i]])
                        ### For an obscure reason the gathering of data includes stations outside of the box
                        df_filt = df[(df['Lon'].astype(float) > lon_tiles[x]) &
                                     (df['Lon'].astype(float) < lon_tiles[
                                         x + 1]) &
                                     (df['Lat'].astype(float) > lat_tiles[y]) &
                                     (df['Lat'].astype(float) < lat_tiles[
                                         y + 1])].copy()
                    else:
                        print('There were stations, but not with temperature :3')
                print(df_filt)
                list_all_stations = pd.concat([list_all_stations, df_filt],
                                              ignore_index=True)
                print(list_all_stations.head(), list_all_stations.tail())
                del df_filt, df, p, poly
                sleep(1)

        # The download has finished.
        list_all_stations.to_csv(self.output_filename,
                                 mode='a',
                                 header=not station_file_exists)
        self.stop_sign = True
        # What to do for the checkpoint file when downloading has finished?
        self.reset_checkpoint()
        return 'Finished downloading stations.'