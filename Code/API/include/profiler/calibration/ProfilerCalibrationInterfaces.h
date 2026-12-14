/*******************************************************************************
 * BSD 3-Clause License
 *
 * Copyright (c) 2016-2025, Mech-Mind Robotics Technologies Co., Ltd.
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are met:
 *
 * 1. Redistributions of source code must retain the above copyright notice, this
 *   list of conditions and the following disclaimer.
 *
 * 2. Redistributions in binary form must reproduce the above copyright notice,
 *   this list of conditions and the following disclaimer in the documentation
 *   and/or other materials provided with the distribution.
 *
 * 3. Neither the name of the copyright holder nor the names of its
 *   contributors may be used to endorse or promote products derived from
 *   this software without specific prior written permission.
 *
 * THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
 * AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
 * IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
 * DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
 * FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
 * DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
 * SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
 * CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
 * OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
 * OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
 *
 * Info:  https://www.mech-mind.com/
 *
 ******************************************************************************/

#pragma once
#include <memory>
#include <optional>
#include <opencv2/core/mat.hpp>
#include "api_global.h"
#include "profiler/ProfileData.h"
#include "profiler/calibration/MultiProfilerErrorStatus.h"
#include "profiler/calibration/ProfilerHandEyeErrorStatus.h"
#include "profiler/calibration/ProfilerCalibrationTypes.h"

namespace mmind {
namespace eye {
class MultiProfilerCalibration;
class MMIND_API_EXPORT ProfilerCalibrationInterfaces
{
public:
    /**
     * @brief Cloud stitching options.
     * This enum defines the options available for stitching point clouds.
     */
    enum class CloudStitchOption {
        RefineStitchParameters = 1, ///< Refine the stitching parameters during cloud stitching.
        OverlapRegionUniformSampling =
            2, ///< Apply uniform sampling to the overlap region during stitching.
    };

    /**
     * @brief Stitching parameter refinement options.
     * This enum defines the options available for stitching parameter refinement.
     */
    enum class StitchParamRefineOption {
        RefineT = 1, ///< Refine the translation parameters.
    };

    using CorrectedResult = TransformedImageInfo;

public:
    ProfilerCalibrationInterfaces();
    ~ProfilerCalibrationInterfaces();

    /**
     * @brief Sets the model of the laser profilers used in the calibration, in the form of a string
     * such as "Mech-Eye LNX-8030".
     * @param [in] cameraModel The laser profiler model.
     * @return Returns true on success and false on failure.
     */
    bool setCalibCameraModel(const std::string& cameraModel);

    /**
     * @brief Initializes the configuration for the primary laser profiler.
     * @param [in] deviceInfo The configuration for the primary laser profiler. See @ref DeviceInfo
     * for details.
     */
    void setMajorDeviceInfo(const DeviceInfo& deviceInfo);

    /**
     * @brief Initializes the configuration for the secondary laser profiler(s).
     * @param [in] deviceInfos The configuration for each secondary laser profiler. See @ref
     * DeviceInfo for details.
     */
    void setMinorDeviceInfos(const std::vector<DeviceInfo>& deviceInfos);

    /**
     * @brief Sets the dimensions of the frustums of the calibration target.
     * @param [in] targetSize The dimensions of the frustums, including the upper base length, lower
     * base length, and height. See @ref TargetSize for details.
     */
    void setCalibTargetSize(const TargetSize& targetSize);

    /**
     * @brief Defines the relative position of the frustums of the calibration target.
     * @param [in] targetPoses The position and orientation of the frustums of the calibration
     * target. See @ref TargetPose for details.
     */
    void setCalibTargetPoses(const std::vector<TargetPose>& targetPoses);

    /**
     * @brief Calculates the calibration results based on the depth maps acquired by the primary and
     * secondary laser profilers.
     * @param [in] majorDepth Depth map acquired by the primary laser profiler.
     * @param [in] minorDepths Depth map(s) acquired by secondary laser profiler(s).
     * @param [in] unifiedMoveDirection Whether to use a unified motion direction vector for both
     * the primary and secondary profilers.
     *  @param[in] majorCameraMoveDirVec Optional predefined motion direction vector of the primary
     * profiler. If not provided, the direction will be estimated from the data.
     * @param [out] calibResults The calibration results and errors. See @ref CalibResult for
     * details.
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    MultiProfilerErrorStatus calculateCalibration(
        const cv::Mat& majorDepth, const std::vector<cv::Mat>& minorDepths,
        std::vector<CalibResult>& calibResults, bool unifiedMoveDirection = true,
        const std::optional<cv::Point3f>& majorCameraMoveDirVec = std::nullopt);

    /**
     * @brief Calibrates the scanning movement direction of a single profiler based two depth maps
     * acquired along a defined axis.
     * @param [in] firstDepth  Depth map from the first scan.
     * @param [in] secondDepth Depth map from the second scan along the same motion axis.
     * @param [in] moveAxis Axis along which movement calibration is to be performed. See @ref
     * ProfilerMovementAxis.
     * @param [in] knownYAxisMoveDir Optional pre-calibrated Y-axis movement vector. If provided,
     * the algorithm will use it as prior information.
     * @param [out] calibResults The resulting movement-direction calibration output. See @ref
     * MoveDirCalibResult for details.
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    MultiProfilerErrorStatus calibrateSingleProfilerMoveDirection(
        const cv::Mat& firstDepth, const cv::Mat& secondDepth, ProfilerMovementAxis moveAxis,
        MoveDirCalibResult& calibResult,
        const std::optional<cv::Point3f>& knownYAxisMoveDir = std::nullopt);

    /**
     * @brief Performs width-expansion calibration for a single profiler based on two depth maps
     * captured at different lateral reference positions.
     * @param [in] firstDepth  Depth map from the initial scan.
     * @param [in] secondDepth  Depth map from the secondary scan with lateral offset.
     * @param [in] refPositionBiases Offsets between the reference positions of the first and second
     * scans. See @ref RefPositionBias for details.
     * @param [in] knownYAxisMoveDir Optional pre-calibrated Y-axis movement direction vector.
     * @param [out] results Estimated stitching parameters and error metrics. See @ref StitchParams.
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    MultiProfilerErrorStatus calibrateSingleProfilerWidthExpansion(
        const cv::Mat& firstDepth, const cv::Mat& secondDepth,
        const std::vector<RefPositionBias>& refPositionBiases, std::vector<StitchParams>& results,
        const std::optional<cv::Point3f>& knownYAxisMoveDir = std::nullopt);

    /**
     * @brief Calculates the calibration results based on the depth maps acquired by the primary and
     * secondary laser profilers.
     * @param [in] matchedPoints The number of matching point groups must be greater than or equal
     * to 3, and they should not be collinear.
     * @param [in] profilerCalibPosition When collecting calibration data, the machine coordinate of
     * the camera's initial position.
     * @param [in] TrussRobotCalibConfig Configuration parameters for truss robot calibration. See
     * @ref TrussRobotCalibConfig for details.
     * @param [out] calibResult The calibration results . See @ref CalibResult for
     * details.
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    ProfilerHandEyeErrorStatus calibrateTrussRobot(
        const std::vector<TrussRobotCalibMatchedPoint>& matchedPoints,
        const TrussRobotCalibConfig& config, TrussRobotCalibResult& calibResult);

    /**
     * @brief Obtain the calibration result function.
     * @param [in] profilerPoint The camera coordinates of the feature points to be transformed.
     * @param [in] profilerCurrentPosition The machine coordinate of the camera's initial position
     * during measurement.
     * @param [in] calibResult The calibration result obtained by the function "getResult()".
     * @param [out] dstPoint Profiler Point to TrussRobot Point.
     * @param [in] tcpOffSet Optional. Set the offset between the current TCP and the TCP used
     * during calibration.
     * @return After the transformation, the machine coordinates of the feature points.
     */
    ProfilerHandEyeErrorStatus transformPointFromProfilerCoord2TrussRobotCoord(
        const cv::Point3f& profilerPoint, const cv::Point3f& profilerCapturePosition,
        const TrussRobotCalibResult& calibResult, cv::Point3f& dstPoint,
        const std::optional<cv::Point3f>& tcpOffSet = std::nullopt);

    /**
     * @brief Correct the profiler output based on its movement direction.
     * @param[in] moveDirVec Unit movement direction vector in the camera coordinate system.
     * @param[in] srcImage Original profiler image (depth and intensity).
     * @param[out] result Corrected output, including depth map, intensity map, and pixel bias.
     * @param[in] options Optional custom output size and resolution settings.
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    MultiProfilerErrorStatus correctProfilerMoveDir(const cv::Point3f& moveDirVec,
                                                    const ProfilerImage& srcImage,
                                                    CorrectedResult& result,
                                                    const MoveDirCorrectionOptions& options = {});

    /**
     * @brief Perform width-expansion stitching for a single profiler (S/Z-type scanning).
     * @param[in] majorImageInfo Image data from the primary scan.
     * @param[in] minorImageInfos Image data from secondary scan segments.
     * @param[in] type Width-expansion scanning mode.
     * @param[out] results Output fused image and stitching metadata.
     * @param[in] multiParams Calibration parameters and error metrics. See @ref StitchParams.
     * @param[in] fusionFlag Whether to merge the overlapping regions between scans.
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    MultiProfilerErrorStatus stitchProfilerWidthExpansion(
        const ImageInfo& majorImageInfo, const std::vector<ImageInfo>& minorImageInfos,
        const WidthExpansionType& type, FusionResult& results,
        const std::vector<StitchParams>& multiParams, bool fusionFlag);

    /**
     * @brief Perform width-expansion stitching for a single profiler (S/Z-type scanning).
     * @param[in] majorImageInfo Image data from the primary scan.
     * @param[in] minorImageInfos Image data from secondary scan segments.
     * @param[in] type Width-expansion scanning mode.
     * @param[out] results Output fused image and stitching metadata.
     * @param[in] multiParams Calibration parameters and error metrics. See @ref StitchParams.
     * @param[in] fusionFlag Whether to merge overlapping regions between scans.
     * @param[in] moveConsistentFlags Flags indicating whether each secondary scan shares the same
     * movement direction as the primary scan.
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    MultiProfilerErrorStatus stitchProfilerWidthExpansion(
        const ImageInfo& majorImageInfo, const std::vector<ImageInfo>& minorImageInfos,
        const WidthExpansionType& type, FusionResult& results,
        const std::vector<StitchParams>& multiParams, bool fusionFlag,
        const std::vector<bool>& moveConsistentFlags);

    /**
     * @brief Saves the calibration data to files in the specified path.
     * @param [in] needSaveAll Specifies whether all data related to the calibration should be
     * saved. When set to "false", only the calibration configurations, results, and errors will
     * be saved. When set to "true" (the default value), the intensity images and depth maps
     * acquired by the laser profilers will also be saved.
     * @param [in] saveFolderName The path where the files should be saved. If left empty, the
     * default path will be used.
     * @return Returns true on success and false on failure.
     */
    bool saveCalibFiles(bool needSaveAll = true, const std::string& saveFolderName = "") const;

    /**
     * @brief Calculates the stitching results when the laser profilers are arranged in the Angle
     * mode (i.e., in the opposite direction or around a circle).
     * @param [in] majorImage Intensity image and depth map from the primary laser profiler.
     * @param [in] minorImages Intensity image(s) and depth map(s) from the secondary laser
     * profiler(s).
     * @param [in] calibResults The calibration results and errors used for stitching, which can be
     * either calculated or loaded from files. See @ref CalibResult for details.
     * @param [out] stitchResults The stitched intensity image and depth map, and transformation
     * result file.
     * @param [in] stitchParams Optional. If left empty, default or previously set calibration
     * parameters will be used for stitching.
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    MultiProfilerErrorStatus stitchImages(
        const ProfilerImage& majorImage, const std::vector<ProfilerImage>& minorImages,
        const std::vector<CalibResult>& calibResults, MultiStitchResult& stitchResults,
        const std::optional<MultiStitchParams>& stitchParams = std::nullopt);

    /**
     * @brief Calculates the stitching results when the laser profilers are arranged in the Wide
     * mode (i.e., side-by-side or in the reversed direction).
     * @param [in] majorImage Intensity image and depth map from the primary laser profiler.
     * @param [in] minorImages Intensity image(s) and depth map(s) from the secondary laser
     * profiler(s).
     * @param [in] calibResults The calibration results and errors used for stitching, which can be
     * either calculated or loaded from files. See @ref CalibResult for details.
     * @param [out] stitchResults The stitched intensity image and depth map and transformation
     * result file.
     * @param [in] stitchParams Optional. If left empty, default or previously set calibration
     * parameters will be used for stitching.
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    MultiProfilerErrorStatus stitchImagesForZParallel(
        const ProfilerImage& majorImage, const std::vector<ProfilerImage>& minorImages,
        const std::vector<CalibResult>& calibResults, MultiStitchResultZParallel& stitchResults,
        const std::optional<MultiStitchParams>& stitchParams = std::nullopt);

    /**
     * @brief Calculates the stitching results for point clouds.
     * @param [in] majorImage Intensity image and depth map from the primary laser profiler.
     * @param [in] minorImages Intensity image(s) and depth map(s) from the secondary laser
     * profiler(s).
     * @param [in] cloudStitchOption Options for cloud stitching.
     * @param [in] paramRefineOption Options for parameter refinement.
     * @param [in] calibResults The calibration results and errors used for stitching, which can be
     * either calculated or loaded from files. See @ref CalibResult for details.
     * @param [in] correctRingError When enabled, the system applies loop closure correction on top
     * of the initial registration, mitigating accumulated errors caused by topological loops to
     * enhance overall fusion quality.
     * @param [in] normalEstimationKnn Number of nearest neighbors used for normal estimation. -1
     * means using the default number of neighbors suitable for most point clouds.
     * @param [in] stitchParams Optional. If left empty, default or previously set calibration
     * parameters will be used for stitching.
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    MultiProfilerErrorStatus stitchPointCloud(
        const ProfilerImage& majorImage, const std::vector<ProfilerImage>& minorImages,
        int cloudStitchOption, int paramRefineOption, const std::vector<CalibResult>& calibResults,
        bool correctRingError = true, int normalEstimationKnn = -1,
        const std::optional<MultiStitchParams>& stitchParams = std::nullopt);

    /**
     * @brief Retrieves the stitched point cloud based on the stitching results.
     * @param pointCloud [out] The untextured point cloud.
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    MultiProfilerErrorStatus getStitchedPointCloud(
        ProfileBatch::UntexturedPointCloud& pointCloud) const;

    /**
     * @brief Retrieves the stitched point cloud based on the stitching results, including
     * texture information.
     * @param texturedPointCloud [out] The textured point cloud.
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    MultiProfilerErrorStatus getStitchedPointCloud(
        ProfileBatch::TexturedPointCloud& texturedPointCloud) const;

    /**
     * @brief Performs fusion based on the stitching results when the laser profilers are arranged
     * in the Wide mode (i.e., side-by-side or in the reversed direction).
     * @param [out] fusionResult The fused intensity image and depth map, and the coordinates of the
     * upper-left pixels of the intensity image and depth map acquired by the primary laser
     * profiler.
     * @param [in] fusionFlag Optional. Specifies whether to perform fusion. If left empty, fusion
     * will be performed.
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    MultiProfilerErrorStatus imageFusionForZParallel(FusionResult& fusionResult,
                                                     const std::vector<bool>& fusionFlag = {});

    /**
     * @brief Performs fusion based on the stitching results when the laser profilers are arranged
     * in the Wide mode (i.e., side-by-side or in the reversed direction).
     *
     * @param [in] stitchResult The stitching results used for fusion under Z-parallel
     * configuration. It contains:
     * - majorStitchImage: The stitched intensity image and depth map of the (virtual) major
     * profiler.
     * - minorStitchResults: The stitched intensity image, depth map, and bias information of the
     *   minor profiler(s), all converted into the coordinate system of the (virtual) major
     * profiler.
     * - majorPixelBiasToCamCoord: The pixel-wise bias of the (virtual) major profiler’s depth image
     *   origin (0,0) relative to the real primary profiler’s camera coordinate system. The bias is
     *   represented in pixels and can be converted to physical units using the image resolution.
     *   The origin of this transformation is the point cloud origin of the real primary profiler.
     *
     * @param [in] majorBias The pixel-wise bias of the (virtual) major profiler relative to the
     * real primary profiler used as the reference in fusion. This parameter is typically:
     * - {0, 0} when the virtual major profiler is the real primary profiler;
     * - retrieved from stitching results when the virtual major profiler is a secondary profiler.
     *
     * @param [out] fusionResult The fused intensity image and depth map, and the coordinates of the
     * upper-left pixels of the fused intensity image and depth map in the real primary profiler’s
     * camera coordinate system.
     *
     * @param [in] fusionFlag Optional. Specifies whether to perform fusion for each minor profiler.
     * If left empty, fusion will be performed for all minor profilers.
     *
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    MultiProfilerErrorStatus imageFusionForZParallel(const MultiStitchResultZParallel& stitchResult,
                                                     const cv::Point2i& majorBias,
                                                     FusionResult& fusionResult,
                                                     const std::vector<bool>& fusionFlag = {});

    /**
     * @brief Saves the stitching results to files in the specified path.
     * @param [in] saveFolderName The path where the files should be saved. If left empty, the
     * default path will be used.
     * @return Returns true on success and false on failure.
     */
    bool saveStitchFiles(const std::string& saveFolderName = "") const;

    /**
     * @brief Saves the stitching results to files in the specified path when the laser profilers
     * are arranged in the Wide mode (i.e., side-by-side or in the reversed direction).
     * @param [in] saveFolderName The path where the files should be saved. If left empty, the
     * default path will be used.
     * @return Returns true on success and false on failure.
     */
    bool saveStitchFilesForZParallel(const std::string& saveFolderName = "") const;

    /**
     * @brief Loads the calibration data from the files in the specified path, typically used before
     * stitching starts.
     * @param [in] loadFolderName The path of the files storing the calibration data to be loaded.
     * @param [in] needLoadAll Specifies whether all data related to the calibration should be
     * loaded. When set to "false", only the calibration configurations, results, and errors will be
     * loaded. When set to "true" (the default value), the intensity images and depth maps acquired
     * by the laser profilers will also be loaded.
     * @return See @ref MultiProfilerErrorStatus for details.
     */
    MultiProfilerErrorStatus loadCalibProperties(const std::string& loadFolderName = "",
                                                 bool needLoadAll = false);
    /**
     * @brief Gets the current calibration results, which can be used for stitching.
     * @return Returns the calibration results and errors. See @ref CalibResult for details.
     */
    std::vector<CalibResult> getCurrentCalibResults() const;

    /**
     * @brief Gets the major device information.
     * This function retrieves the information of the primary device used in the calibration
     * or processing pipeline.
     * @return Returns a `DeviceInfo` object containing the details of the major device.
     */
    DeviceInfo getMajorDeviceInfo() const;

    /**
     * @brief Gets the target size.
     * This function retrieves the size of the calibration target.
     * @return Returns a `TargetSize` object representing the size of the target.
     */
    TargetSize getTargetSize() const;

    /**
     * @brief Gets the camera model identifier.
     * This function retrieves the model name of the profiler.
     * @return Returns a string containing the camera model name.
     */
    std::string getCameraModel() const;

    /**
     * @brief Gets the minor devices' information.
     * This function retrieves a list of information for all minor devices in the system.
     * @return Returns a vector of `DeviceInfo` containing details of the minor devices.
     */
    std::vector<DeviceInfo> getMinorDeviceInfos() const;

    /**
     * @brief Gets the calibration target poses.
     * This function retrieves the spatial positions and orientations of the calibration target
     * captured during the calibration process.
     * @return Returns a vector of `TargetPose` containing the captured pose data.
     */
    std::vector<TargetPose> getTargetPoses() const;

    /**
     * @brief Constructs a new `ProfilerCalibrationInterfaces` object with specified parameters.
     * This constructor initializes the calibration interface with the provided camera model,
     * device information, target size, and target poses.
     * @param [in] cameraModel A string representing the camera model (e.g., "Mech-Eye LNX-8030").
     * @param [in] majorDeviceInfo A structure containing the configuration parameters of the
     * major device.
     * @param [in] minorDeviceInfos A vector of `DeviceInfo` structures containing configuration
     * data for each minor device.
     * @param [in] targetSize A structure defining the size of the calibration target.
     * @param [in] targetPoses A vector of `TargetPose` structures describing the positions and
     * orientations of the calibration targets.
     */
    ProfilerCalibrationInterfaces(const std::string& cameraModel, const DeviceInfo& majorDeviceInfo,
                                  const std::vector<DeviceInfo>& minorDeviceInfos,
                                  const TargetSize& targetSize,
                                  const std::vector<TargetPose>& targetPoses);

    /**
     * @brief Constructs a new `ProfilerCalibrationInterfaces` object with specified parameters.
     * This constructor initializes the calibration interface with the provided camera model,
     * device information, target size, and target poses.
     * @param [in] cameraModel A string representing the camera model (e.g., "Mech-Eye LNX-8030").
     * @param [in] profilerDeviceInfo A structure containing the configuration parameters of the
     * major device.
     * @param [in] targetSize A structure defining the size of the calibration target.
     * @param [in] targetPoses A vector of `TargetPose` structures describing the positions and
     * orientations of the calibration targets.
     */
    ProfilerCalibrationInterfaces(const std::string& cameraModel,
                                  const DeviceInfo& profilerDeviceInfo,

                                  const TargetSize& targetSize,
                                  const std::vector<TargetPose>& targetPoses);

private:
    friend class InternalInterfaces;
    std::unique_ptr<MultiProfilerCalibration> calibrationInstance;
};

} // namespace eye

} // namespace mmind
